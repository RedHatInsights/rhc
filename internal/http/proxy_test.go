package httpapi

import (
	"crypto/tls"
	"encoding/base64"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestTransportProxyRejectsInvalidURI(t *testing.T) {
	for _, tc := range []struct {
		name string
		uri  string
	}{
		{name: "unsupported scheme", uri: "ftp://proxy.example.com:3128"},
		{name: "missing host", uri: "/proxy"},
		{name: "malformed", uri: "http://proxy.example.com:notaport"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := (Proxy{URI: tc.uri}).transportProxy(); err == nil {
				t.Fatalf("transportProxy() with URI %q: expected an error, got none", tc.uri)
			}
		})
	}
}

// TestTransportProxyErrorDoesNotLeakPassword guards the redaction of a parse
// error whose input carries credentials. url.Parse echoes its input verbatim,
// so the error must not simply wrap the url.Value.
func TestTransportProxyErrorDoesNotLeakPassword(t *testing.T) {
	_, err := Proxy{URI: "http://user:s3cr3t@proxy.example.com:notaport"}.transportProxy()
	if err == nil {
		t.Fatal("transportProxy() with a malformed URI: expected an error, got none")
	}
	if strings.Contains(err.Error(), "s3cr3t") {
		t.Errorf("error %q leaks the proxy password", err)
	}
}

func TestTransportProxyCredentials(t *testing.T) {
	for _, tc := range []struct {
		name         string
		proxy        Proxy
		wantUser     string
		wantPassword string
	}{
		{
			name:         "user and password",
			proxy:        Proxy{URI: "http://proxy.example.com:3128", User: "user", Password: "p@ss:w/rd"},
			wantUser:     "user",
			wantPassword: "p@ss:w/rd",
		},
		{
			name:     "user without password",
			proxy:    Proxy{URI: "http://proxy.example.com:3128", User: "user"},
			wantUser: "user",
		},
		{
			name:         "credentials embedded in the URI are kept",
			proxy:        Proxy{URI: "http://user:embedded@proxy.example.com:3128"},
			wantUser:     "user",
			wantPassword: "embedded",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			proxyFunc, err := tc.proxy.transportProxy()
			if err != nil {
				t.Fatalf("transportProxy() unexpected error: %v", err)
			}
			req := httptest.NewRequest(http.MethodPost, "https://cert.console.redhat.com/api/ingress/v1/upload", nil)
			got, err := proxyFunc(req)
			if err != nil {
				t.Fatalf("proxyFunc() unexpected error: %v", err)
			}
			if got.Host != "proxy.example.com:3128" {
				t.Errorf("proxy host = %q, want %q", got.Host, "proxy.example.com:3128")
			}
			user := got.User.Username()
			if user != tc.wantUser {
				t.Errorf("proxy user = %q, want %q", user, tc.wantUser)
			}
			password, _ := got.User.Password()
			if password != tc.wantPassword {
				t.Errorf("proxy password = %q, want %q", password, tc.wantPassword)
			}
		})
	}
}

// TestTransportProxyFallsBackToEnvironment verifies that an empty proxy URI
// keeps net/http's environment behavior instead of disabling proxying. The
// result is compared with http.ProxyFromEnvironment itself because that
// function caches the environment on first use, so a hardcoded expectation
// would depend on test order.
func TestTransportProxyFallsBackToEnvironment(t *testing.T) {
	t.Setenv("HTTP_PROXY", "http://env-proxy.example.com:3128")
	t.Setenv("HTTPS_PROXY", "http://env-proxy.example.com:3128")
	t.Setenv("NO_PROXY", "")

	proxyFunc, err := (Proxy{}).transportProxy()
	if err != nil {
		t.Fatalf("transportProxy() unexpected error: %v", err)
	}
	req := httptest.NewRequest(http.MethodPost, "https://cert.console.redhat.com/api/ingress/v1/upload", nil)
	got, err := proxyFunc(req)
	if err != nil {
		t.Fatalf("proxyFunc() unexpected error: %v", err)
	}
	want, err := http.ProxyFromEnvironment(req)
	if err != nil {
		t.Fatalf("ProxyFromEnvironment() unexpected error: %v", err)
	}
	if (got == nil) != (want == nil) {
		t.Fatalf("proxy = %v, want the environment result %v", got, want)
	}
	if got != nil && got.String() != want.String() {
		t.Errorf("proxy = %q, want the environment result %q", got, want)
	}
}

// TestHTTPClientUsesConfiguredProxy is the regression test for a collector
// that ignored the configured proxy: the request must reach the proxy, not
// the target.
func TestHTTPClientUsesConfiguredProxy(t *testing.T) {
	proxyHits := make(chan string, 1)
	proxySrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Non-blocking send: a second request must not hang the test.
		select {
		case proxyHits <- r.Host:
		default:
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer proxySrv.Close()

	client, err := NewHTTPClient(&tls.Config{}, Timeouts{Request: 5 * time.Second}, Proxy{URI: proxySrv.URL})
	if err != nil {
		t.Fatalf("NewHTTPClient() unexpected error: %v", err)
	}

	req, err := http.NewRequest(http.MethodPost, "http://ingress.example.com/api/ingress/v1/upload", nil)
	if err != nil {
		t.Fatalf("NewRequest() unexpected error: %v", err)
	}
	resp, err := client.Do(req)
	if err != nil {
		t.Fatalf("Do() unexpected error: %v", err)
	}
	defer func() {
		if closeErr := resp.Body.Close(); closeErr != nil {
			t.Logf("closing response body: %v", closeErr)
		}
	}()
	if resp.StatusCode != http.StatusOK {
		t.Errorf("status = %d, want %d", resp.StatusCode, http.StatusOK)
	}
	if got := <-proxyHits; got != "ingress.example.com" {
		t.Errorf("proxy received host %q, want %q", got, "ingress.example.com")
	}
}

// TestHTTPClientNoProxyBypass verifies that a host listed in no-proxy is
// reached directly and that the same host is proxied when it is not listed.
func TestHTTPClientNoProxyBypass(t *testing.T) {
	target := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))
	defer target.Close()

	for _, tc := range []struct {
		name     string
		noProxy  string
		wantHits int32
		wantCode int
	}{
		{name: "listed host bypasses the proxy", noProxy: "127.0.0.1", wantHits: 0, wantCode: http.StatusNoContent},
		{name: "unlisted host uses the proxy", noProxy: "", wantHits: 1, wantCode: http.StatusOK},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var hits atomic.Int32
			proxySrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				hits.Add(1)
				w.WriteHeader(http.StatusOK)
			}))
			defer proxySrv.Close()

			client, err := NewHTTPClient(&tls.Config{}, Timeouts{Request: 5 * time.Second},
				Proxy{URI: proxySrv.URL, NoProxy: tc.noProxy})
			if err != nil {
				t.Fatalf("NewHTTPClient() unexpected error: %v", err)
			}
			req, err := http.NewRequest(http.MethodPost, target.URL, nil)
			if err != nil {
				t.Fatalf("NewRequest() unexpected error: %v", err)
			}
			resp, err := client.Do(req)
			if err != nil {
				t.Fatalf("Do() unexpected error: %v", err)
			}
			defer func() {
				if closeErr := resp.Body.Close(); closeErr != nil {
					t.Logf("closing response body: %v", closeErr)
				}
			}()

			if resp.StatusCode != tc.wantCode {
				t.Errorf("status = %d, want %d", resp.StatusCode, tc.wantCode)
			}
			if got := hits.Load(); got != tc.wantHits {
				t.Errorf("proxy hits = %d, want %d", got, tc.wantHits)
			}
		})
	}
}

// TestHTTPClientSendsProxyCredentials verifies the credentials resolved from
// the configuration reach the proxy, percent-encoded.
func TestHTTPClientSendsProxyCredentials(t *testing.T) {
	authCh := make(chan string, 1)
	proxySrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case authCh <- r.Header.Get("Proxy-Authorization"):
		default:
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer proxySrv.Close()

	client, err := NewHTTPClient(&tls.Config{}, Timeouts{Request: 5 * time.Second},
		Proxy{URI: proxySrv.URL, User: "user", Password: "p@ss:word"})
	if err != nil {
		t.Fatalf("NewHTTPClient() unexpected error: %v", err)
	}
	req, err := http.NewRequest(http.MethodPost, "http://ingress.example.com/api/ingress/v1/upload", nil)
	if err != nil {
		t.Fatalf("NewRequest() unexpected error: %v", err)
	}
	resp, err := client.Do(req)
	if err != nil {
		t.Fatalf("Do() unexpected error: %v", err)
	}
	defer func() {
		if closeErr := resp.Body.Close(); closeErr != nil {
			t.Logf("closing response body: %v", closeErr)
		}
	}()

	want := "Basic " + base64.StdEncoding.EncodeToString([]byte("user:p@ss:word"))
	if got := <-authCh; got != want {
		t.Errorf("Proxy-Authorization = %q, want %q", got, want)
	}
}

func TestNoProxyMatches(t *testing.T) {
	for _, tc := range []struct {
		name    string
		noProxy string
		url     url.URL
		want    bool
	}{
		{name: "empty list", noProxy: "", url: url.URL{Scheme: "https", Host: "cert.console.redhat.com"}},
		{name: "wildcard", noProxy: "*", url: url.URL{Scheme: "https", Host: "cert.console.redhat.com"}, want: true},
		{name: "wildcard among other entries", noProxy: "example.com,*", url: url.URL{Scheme: "https", Host: "other.org"}, want: true},
		{name: "domain itself", noProxy: "example.com", url: url.URL{Scheme: "https", Host: "example.com"}, want: true},
		{name: "subdomain", noProxy: "example.com", url: url.URL{Scheme: "https", Host: "a.b.example.com"}, want: true},
		{name: "domain suffix is not a substring match", noProxy: "example.com", url: url.URL{Scheme: "https", Host: "notexample.com"}},
		{name: "leading dot", noProxy: ".example.com", url: url.URL{Scheme: "https", Host: "example.com"}, want: true},
		{name: "leading dot subdomain", noProxy: ".example.com", url: url.URL{Scheme: "https", Host: "sub.example.com"}, want: true},
		{name: "case insensitive", noProxy: "EXAMPLE.com", url: url.URL{Scheme: "https", Host: "Example.COM"}, want: true},
		{name: "surrounding spaces", noProxy: " example.com , other.org ", url: url.URL{Scheme: "https", Host: "other.org"}, want: true},
		{name: "ip literal", noProxy: "127.0.0.1", url: url.URL{Scheme: "http", Host: "127.0.0.1:8080"}, want: true},
		{name: "ip literal is not a name suffix", noProxy: "127.0.0.1", url: url.URL{Scheme: "https", Host: "10.127.0.0.1"}},
		{name: "cidr match", noProxy: "10.0.0.0/8", url: url.URL{Scheme: "https", Host: "10.1.2.3"}, want: true},
		{name: "cidr mismatch", noProxy: "10.0.0.0/8", url: url.URL{Scheme: "https", Host: "11.1.2.3"}},
		{name: "port matches", noProxy: "example.com:3128", url: url.URL{Scheme: "https", Host: "example.com:3128"}, want: true},
		{name: "port mismatch uses scheme default", noProxy: "example.com:3128", url: url.URL{Scheme: "https", Host: "example.com"}},
		{name: "entry without port matches any port", noProxy: "example.com", url: url.URL{Scheme: "https", Host: "example.com:8443"}, want: true},
		{name: "ipv6 literal", noProxy: "[::1]", url: url.URL{Scheme: "http", Host: "[::1]:8080"}, want: true},
		{name: "missing host", noProxy: "example.com", url: url.URL{Scheme: "https"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := parseNoProxy(tc.noProxy).matches(&tc.url); got != tc.want {
				t.Errorf("parseNoProxy(%q).matches(%q) = %v, want %v", tc.noProxy, tc.url.String(), got, tc.want)
			}
		})
	}
}

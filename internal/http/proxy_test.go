package httpapi

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"errors"
	"io"
	"log"
	"net"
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
			if _, _, err := (Proxy{URI: tc.uri}).transportProxy(); err == nil {
				t.Fatalf("transportProxy() with URI %q: expected an error, got none", tc.uri)
			}
		})
	}
}

// TestTransportProxyErrorDoesNotLeakPassword guards the redaction of a parse
// error whose input carries credentials. url.Parse echoes its input verbatim,
// so the error must not simply wrap the url.Value.
func TestTransportProxyErrorDoesNotLeakPassword(t *testing.T) {
	_, _, err := Proxy{URI: "http://user:s3cr3t@proxy.example.com:notaport"}.transportProxy()
	if err == nil {
		t.Fatal("transportProxy() with a malformed URI: expected an error, got none")
	}
	if strings.Contains(err.Error(), "s3cr3t") {
		t.Errorf("error %q leaks the proxy password", err)
	}
}

// TestTransportProxyPasswordWithoutUser guards the fail-early check. A
// password without a user would otherwise be silently dropped, and the upload
// would fail with 407 only once it reached the proxy.
func TestTransportProxyPasswordWithoutUser(t *testing.T) {
	_, _, err := Proxy{URI: "http://proxy.example.com:3128", Password: "s3cr3t"}.transportProxy()
	if err == nil {
		t.Fatal("transportProxy() with password but no user: expected an error, got none")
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
			proxyFunc, _, err := tc.proxy.transportProxy()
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

	proxyFunc, proxyURL, err := (Proxy{}).transportProxy()
	if err != nil {
		t.Fatalf("transportProxy() unexpected error: %v", err)
	}
	if proxyURL != nil {
		t.Errorf("transportProxy() returned the proxy URL %q for an environment proxy, want nil", proxyURL)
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

// TestProxyTLSConfigIsIndependentOfIngress encodes what the proxy hop must not
// inherit from the ingress configuration: the RHSM consumer certificate, the
// ingress trust store, and the ingress verification policy.
func TestProxyTLSConfigIsIndependentOfIngress(t *testing.T) {
	cfg := proxyTLSConfig()
	if len(cfg.Certificates) != 0 {
		t.Errorf("proxy TLS config carries %d client certificate(s), want none", len(cfg.Certificates))
	}
	if cfg.InsecureSkipVerify {
		t.Error("proxy TLS config skips verification, want the proxy certificate verified")
	}
	if cfg.RootCAs != nil {
		t.Error("proxy TLS config uses a custom trust store, want the system trust store")
	}
}

// TestHTTPClientHTTPSProxyVerifiesProxyCertificate verifies that an HTTPS
// proxy is not trusted just because the ingress configuration disables
// certificate verification for testing: verifying the ingress and verifying
// the proxy are separate decisions.
func TestHTTPClientHTTPSProxyVerifiesProxyCertificate(t *testing.T) {
	proxySrv := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	// The rejected handshake is expected, so keep it out of the test output.
	proxySrv.Config.ErrorLog = log.New(io.Discard, "", 0)
	proxySrv.StartTLS()
	defer proxySrv.Close()

	client, err := NewHTTPClient(&tls.Config{InsecureSkipVerify: true}, Timeouts{Request: 5 * time.Second},
		Proxy{URI: proxySrv.URL})
	if err != nil {
		t.Fatalf("NewHTTPClient() unexpected error: %v", err)
	}
	req, err := http.NewRequest(http.MethodPost, "https://ingress.example.com/api/ingress/v1/upload", nil)
	if err != nil {
		t.Fatalf("NewRequest() unexpected error: %v", err)
	}

	// The test proxy serves a self-signed certificate, so the request must fail
	// with a verification error instead of reaching the proxy.
	resp, err := client.Do(req)
	if err == nil {
		_ = resp.Body.Close()
		t.Fatal("Do() succeeded, want the HTTPS proxy certificate verified against the system trust store")
	}
	var verifyErr *tls.CertificateVerificationError
	if !errors.As(err, &verifyErr) {
		t.Fatalf("Do() error = %v, want a certificate verification error", err)
	}
}

// TestHTTPClientHTTPSProxyUploadThroughConnect covers a successful upload
// tunnelled through an HTTPS proxy: the proxy receives the CONNECT request
// with its authorization header but no client certificate, and the RHSM
// consumer certificate is offered to the ingress only, reached through the
// tunnel.
func TestHTTPClientHTTPSProxyUploadThroughConnect(t *testing.T) {
	ingressCerts := make(chan []*x509.Certificate, 1)
	ingress := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case ingressCerts <- r.TLS.PeerCertificates:
		default:
		}
		w.WriteHeader(http.StatusNoContent)
	}))
	ingress.TLS = &tls.Config{ClientAuth: tls.RequestClientCert}
	ingress.Config.ErrorLog = log.New(io.Discard, "", 0)
	ingress.StartTLS()
	defer ingress.Close()

	connectAuth := make(chan string, 1)
	proxyCerts := make(chan []*x509.Certificate, 1)
	proxy := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case connectAuth <- r.Header.Get("Proxy-Authorization"):
		default:
		}
		if r.TLS != nil {
			select {
			case proxyCerts <- r.TLS.PeerCertificates:
			default:
			}
		}
		hj, ok := w.(http.Hijacker)
		if !ok {
			t.Error("proxy response writer cannot hijack the connection")
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		client, _, err := hj.Hijack()
		if err != nil {
			t.Errorf("hijacking the proxied connection: %v", err)
			return
		}
		ingressConn, err := net.Dial("tcp", r.Host)
		if err != nil {
			t.Errorf("dialing the ingress behind the proxy: %v", err)
			_ = client.Close()
			return
		}
		defer func() { _ = ingressConn.Close() }()
		if _, err := client.Write([]byte("HTTP/1.1 200 Connection Established\r\n\r\n")); err != nil {
			t.Errorf("answering the CONNECT request: %v", err)
			_ = client.Close()
			return
		}
		go func() {
			defer func() { _ = ingressConn.Close() }()
			_, _ = io.Copy(ingressConn, client)
		}()
		_, _ = io.Copy(client, ingressConn)
		_ = client.Close()
	}))
	proxy.TLS = &tls.Config{ClientAuth: tls.RequestClientCert}
	proxy.Config.ErrorLog = log.New(io.Discard, "", 0)
	proxy.StartTLS()
	defer proxy.Close()

	// The proxy hop verifies against the proxy's trust store only: neither the
	// ingress certificate nor its trust store appears there.
	proxyCAPool := x509.NewCertPool()
	proxyCAPool.AddCert(proxy.Certificate())
	t.Cleanup(func() { newProxyTLSConfig = proxyTLSConfig })
	newProxyTLSConfig = func() *tls.Config { return &tls.Config{RootCAs: proxyCAPool} }

	ingressPool := x509.NewCertPool()
	ingressPool.AddCert(ingress.Certificate())
	client, err := NewHTTPClient(&tls.Config{
		RootCAs:      ingressPool,
		Certificates: []tls.Certificate{ingress.TLS.Certificates[0]},
	}, Timeouts{Request: 5 * time.Second}, Proxy{URI: proxy.URL, User: "user", Password: "p@ss:word"})
	if err != nil {
		t.Fatalf("NewHTTPClient() unexpected error: %v", err)
	}
	defer client.CloseIdleConnections()

	req, err := http.NewRequest(http.MethodPost, ingress.URL+"/api/ingress/v1/upload", nil)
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

	if resp.StatusCode != http.StatusNoContent {
		t.Errorf("status = %d, want %d", resp.StatusCode, http.StatusNoContent)
	}
	wantAuth := "Basic " + base64.StdEncoding.EncodeToString([]byte("user:p@ss:word"))
	if got := <-connectAuth; got != wantAuth {
		t.Errorf("Proxy-Authorization = %q, want %q", got, wantAuth)
	}
	if got := <-proxyCerts; len(got) != 0 {
		t.Errorf("proxy received %d client certificate(s), want none", len(got))
	}
	if got := <-ingressCerts; len(got) == 0 {
		t.Error("ingress received no client certificate, want the RHSM consumer certificate")
	}
}

// TestHTTPClientHTTPSProxyNoProxyBypassUsesIngressTLS verifies that a host
// bypassing an HTTPS proxy through no-proxy is still dialled with the ingress
// configuration: its trust store and its client certificate. The proxy is
// unreachable on purpose to prove it is not involved.
func TestHTTPClientHTTPSProxyNoProxyBypassUsesIngressTLS(t *testing.T) {
	peerCerts := make(chan []*x509.Certificate, 1)
	ingress := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case peerCerts <- r.TLS.PeerCertificates:
		default:
		}
		w.WriteHeader(http.StatusNoContent)
	}))
	ingress.TLS = &tls.Config{ClientAuth: tls.RequestClientCert}
	ingress.StartTLS()
	defer ingress.Close()

	pool := x509.NewCertPool()
	pool.AddCert(ingress.Certificate())
	clientCert := ingress.TLS.Certificates[0]

	client, err := NewHTTPClient(&tls.Config{
		RootCAs:      pool,
		Certificates: []tls.Certificate{clientCert},
	}, Timeouts{Request: 5 * time.Second}, Proxy{URI: "https://127.0.0.1:1", NoProxy: "127.0.0.1"})
	if err != nil {
		t.Fatalf("NewHTTPClient() unexpected error: %v", err)
	}
	req, err := http.NewRequest(http.MethodPost, ingress.URL, nil)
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

	if resp.StatusCode != http.StatusNoContent {
		t.Errorf("status = %d, want %d", resp.StatusCode, http.StatusNoContent)
	}
	if got := <-peerCerts; len(got) == 0 {
		t.Error("ingress received no client certificate, want the RHSM consumer certificate")
	}
}

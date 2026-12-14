package httpapi

import (
	"context"
	"crypto/tls"
	"net"
	"net/http"
	"net/url"
	"time"
)

// Timeouts holds the HTTP timeouts applied to a client, resolved from
// rhc.conf's [http.timeout] section.
type Timeouts struct {
	// Connect bounds establishing the TCP connection.
	Connect time.Duration
	// Request bounds the whole request/response, including the body.
	Request time.Duration
	// Idle bounds how long an idle keep-alive connection is kept open.
	Idle time.Duration
}

// NewHTTPClient returns an HTTP client configured with the given TLS
// configuration, timeouts, and forward proxy for secure uploads.
//
// An invalid proxy is an error rather than a silently ignored setting: falling
// back to a direct connection would bypass the proxy the administrator
// configured, which is exactly the failure this client must not hide.
func NewHTTPClient(tlsConfig *tls.Config, timeouts Timeouts, proxy Proxy) (*http.Client, error) {
	proxyFunc, proxyURL, err := proxy.transportProxy()
	if err != nil {
		return nil, err
	}
	dialer := &net.Dialer{
		Timeout:   timeouts.Connect,
		KeepAlive: 30 * time.Second,
	}

	var rt http.RoundTripper
	if proxyURL != nil && proxyURL.Scheme == "https" {
		// An HTTPS proxy needs TLS settings of its own (see proxyTLSConfig),
		// but a transport applies TLSClientConfig to its proxy hop as well,
		// so the hops cannot be told apart inside one transport's dialer.
		// Instead, pick the TLS settings from the route the configuration
		// selects for the request: a bypassing host goes through direct,
		// which dials with the ingress TLS configuration, and every other
		// request goes through proxied, whose only TLS dial is the hop to
		// the proxy.
		direct := newTransport(tlsConfig, dialer, timeouts, nil)
		proxied := newTransport(tlsConfig, dialer, timeouts, func(*http.Request) (*url.URL, error) {
			return proxyURL, nil
		})
		proxied.DialTLSContext = proxyHopTLSDialer(proxied, dialer)
		rt = &routeTransport{noProxy: parseNoProxy(proxy.NoProxy), direct: direct, proxied: proxied}
	} else {
		// Without an HTTPS proxy no dial needs custom TLS settings: an HTTP
		// proxy is plain TCP, and a proxy taken from the environment keeps
		// the shared configuration, its behaviour unchanged by this client.
		rt = newTransport(tlsConfig, dialer, timeouts, proxyFunc)
	}
	return &http.Client{
		Timeout:   timeouts.Request,
		Transport: rt,
	}, nil
}

// newTransport returns a transport with the ingress TLS configuration and the
// given proxy function, which is nil for a transport that never proxies.
func newTransport(tlsConfig *tls.Config, dialer *net.Dialer, timeouts Timeouts, proxyFunc func(*http.Request) (*url.URL, error)) *http.Transport {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = tlsConfig.Clone()
	transport.Proxy = proxyFunc
	transport.DialContext = dialer.DialContext
	transport.IdleConnTimeout = timeouts.Idle
	return transport
}

// routeTransport picks the transport for each request from the route the
// configuration selects for it. A host bypassing the proxy through
// http.proxy.no-proxy is sent through direct, which dials with the ingress
// TLS configuration; every other request is sent through proxied, whose only
// TLS dial is the hop to the HTTPS proxy, dialled with the proxy's own TLS
// settings.
type routeTransport struct {
	noProxy noProxy
	direct  *http.Transport
	proxied *http.Transport
}

func (rt *routeTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	if rt.noProxy.matches(req.URL) {
		return rt.direct.RoundTrip(req)
	}
	return rt.proxied.RoundTrip(req)
}

// CloseIdleConnections closes the idle connections of both routes, keeping
// http.Client's CloseIdleConnections working through the wrapper.
func (rt *routeTransport) CloseIdleConnections() {
	rt.direct.CloseIdleConnections()
	rt.proxied.CloseIdleConnections()
}

// proxyTLSConfig is the TLS configuration for the hop to an HTTPS proxy. It
// deliberately carries none of the ingress settings: the RHSM consumer
// certificate authenticates rhc to the ingress only, so it must not be offered
// to a proxy, and the ingress trust store and tls.verify policy must not
// decide whether the proxy's own certificate is trusted. The proxy certificate
// is verified against the system trust store.
func proxyTLSConfig() *tls.Config {
	return &tls.Config{}
}

// newProxyTLSConfig is proxyTLSConfig as a variable, so tests can trust a
// test proxy without changing the trust store of the whole process.
var newProxyTLSConfig = proxyTLSConfig

// proxyHopTLSDialer returns the DialTLSContext for a transport whose proxy is
// an HTTPS proxy. The transport would otherwise apply TLSClientConfig to the
// proxy hop too, offering the RHSM consumer certificate to the proxy and
// letting the ingress verification policy decide whether the proxy is trusted.
// Every TLS dial this transport performs is the hop to the proxy, so the dial
// always uses the proxy's own TLS settings; the transport still wraps the
// CONNECT tunnel with TLSClientConfig for the ingress hop.
func proxyHopTLSDialer(transport *http.Transport, dialer *net.Dialer) func(context.Context, string, string) (net.Conn, error) {
	return func(ctx context.Context, network, addr string) (net.Conn, error) {
		host, _, err := net.SplitHostPort(addr)
		if err != nil {
			return nil, err
		}
		tlsConfig := newProxyTLSConfig()
		if tlsConfig.ServerName == "" {
			tlsConfig.ServerName = host
		}

		conn, err := dialer.DialContext(ctx, network, addr)
		if err != nil {
			return nil, err
		}
		if transport.TLSHandshakeTimeout > 0 {
			var cancel context.CancelFunc
			ctx, cancel = context.WithTimeout(ctx, transport.TLSHandshakeTimeout)
			defer cancel()
		}
		tlsConn := tls.Client(conn, tlsConfig)
		if err := tlsConn.HandshakeContext(ctx); err != nil {
			_ = conn.Close()
			return nil, err
		}
		return tlsConn, nil
	}
}

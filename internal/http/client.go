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
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = tlsConfig.Clone()
	transport.Proxy = proxyFunc
	transport.DialContext = dialer.DialContext
	transport.IdleConnTimeout = timeouts.Idle
	if proxyURL != nil && proxyURL.Scheme == "https" {
		transport.DialTLSContext = tunnelTLSDialer(transport, dialer, proxyURL)
	}
	return &http.Client{
		Timeout:   timeouts.Request,
		Transport: transport,
	}, nil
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

// tunnelTLSDialer returns the DialTLSContext used when the proxy is reached
// over TLS. http.Transport applies TLSClientConfig to the proxy hop as well as
// to the tunnelled ingress connection, so without it an HTTPS proxy would
// receive the RHSM consumer certificate and would inherit the ingress
// verification policy. The proxy hop is dialled with proxyTLSConfig instead;
// the transport still wraps the tunnel with TLSClientConfig for the ingress
// hop, and a host bypassing the proxy through no-proxy is dialled here with
// TLSClientConfig, as the transport would have done.
//
// A proxy taken from the environment keeps the shared configuration: its
// scheme is not known here, and its behaviour is unchanged by this client.
func tunnelTLSDialer(transport *http.Transport, dialer *net.Dialer, proxyURL *url.URL) func(context.Context, string, string) (net.Conn, error) {
	proxyAddr := proxyURL.Host
	if proxyURL.Port() == "" {
		proxyAddr = net.JoinHostPort(proxyURL.Hostname(), "443")
	}
	return func(ctx context.Context, network, addr string) (net.Conn, error) {
		host, _, err := net.SplitHostPort(addr)
		if err != nil {
			return nil, err
		}
		var tlsConfig *tls.Config
		if addr == proxyAddr {
			tlsConfig = proxyTLSConfig()
		} else {
			// Cloned because the ServerName below is per-connection.
			tlsConfig = transport.TLSClientConfig.Clone()
		}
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

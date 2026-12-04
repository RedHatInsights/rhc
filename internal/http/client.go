package httpapi

import (
	"crypto/tls"
	"net"
	"net/http"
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
	proxyFunc, err := proxy.transportProxy()
	if err != nil {
		return nil, err
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = tlsConfig.Clone()
	transport.Proxy = proxyFunc
	transport.DialContext = (&net.Dialer{
		Timeout:   timeouts.Connect,
		KeepAlive: 30 * time.Second,
	}).DialContext
	transport.IdleConnTimeout = timeouts.Idle
	return &http.Client{
		Timeout:   timeouts.Request,
		Transport: transport,
	}, nil
}

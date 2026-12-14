package httpapi

import (
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/url"
	"strings"
)

// Proxy is the forward proxy configuration applied to an HTTP client. It
// mirrors the effective proxy settings that internal/rhcconf resolves from
// rhc.conf's [http.proxy] section and rhsm.conf's [server] proxy fields.
type Proxy struct {
	// URI is the proxy URI, e.g. "http://proxy.example.org:3128". An empty
	// URI means no proxy is configured.
	URI string
	// User and Password are the optional proxy credentials. They are kept
	// separate from URI so a password never has to be part of a URI that may
	// reach a log.
	User     string
	Password string
	// NoProxy is a comma-separated list of hosts or domains that bypass the
	// proxy.
	NoProxy string
}

// transportProxy returns the Proxy function for http.Transport together with
// the parsed proxy URL, which is nil when the proxy comes from the
// environment. With no configured URI, net/http's environment-based default is
// kept, so HTTP_PROXY/HTTPS_PROXY/NO_PROXY behave as they did before. A
// configured proxy takes precedence over the environment, mirroring
// subscription-manager, which also stops consulting the environment once
// server.proxy_hostname is set.
func (p Proxy) transportProxy() (func(*http.Request) (*url.URL, error), *url.URL, error) {
	if p.URI == "" {
		return http.ProxyFromEnvironment, nil, nil
	}

	proxyURL, err := url.Parse(p.URI)
	if err != nil {
		// url.Parse echoes its input verbatim, so unwrap it to keep a
		// password embedded in the URI out of the error.
		return nil, nil, fmt.Errorf("invalid proxy URI: %w", redactURLError(err))
	}
	if proxyURL.Scheme != "http" && proxyURL.Scheme != "https" {
		return nil, nil, fmt.Errorf("invalid proxy URI %q: scheme must be http or https", proxyURL.Redacted())
	}
	if proxyURL.Host == "" {
		return nil, nil, fmt.Errorf("invalid proxy URI %q: missing host", proxyURL.Redacted())
	}

	if p.Password != "" && p.User == "" {
		// A password without a user cannot produce working credentials, so it
		// is a misconfiguration (http.proxy.password without http.proxy.user,
		// or server.proxy_password without server.proxy_user). Fail early
		// instead of silently dropping the password and letting the upload
		// fail with 407 Proxy Authentication Required at request time.
		return nil, nil, fmt.Errorf("invalid proxy: password set without user")
	}

	switch {
	case p.User == "":
		// Keep credentials embedded in the URI, if any.
	case p.Password != "":
		// url.UserPassword percent-encodes both parts, so a password
		// containing '@' or ':' cannot corrupt the proxy URI.
		proxyURL.User = url.UserPassword(p.User, p.Password)
	default:
		proxyURL.User = url.User(p.User)
	}

	noProxy := parseNoProxy(p.NoProxy)
	return func(req *http.Request) (*url.URL, error) {
		if noProxy.matches(req.URL) {
			return nil, nil
		}
		return proxyURL, nil
	}, proxyURL, nil
}

// redactURLError strips the raw URL from a url.Parse failure. A url.Parse
// error is a *url.Error whose Error() echoes the input verbatim, so a URI with
// embedded credentials would otherwise leak the password into logs and
// journals. Unwrapping to the inner reason keeps the diagnostic without it.
func redactURLError(err error) error {
	var uerr *url.Error
	if errors.As(err, &uerr) {
		return uerr.Err
	}
	return err
}

// noProxy is a parsed http.proxy.no-proxy list. An entry either names a host
// (a domain also matches its subdomains) or an IP network, optionally
// restricted to a single port.
type noProxy struct {
	all     bool
	entries []noProxyEntry
}

// noProxyEntry is one parsed no-proxy list entry. Exactly one of net, ip, and
// host is set.
type noProxyEntry struct {
	// host is a lower-case domain or IP-literal-less hostname with any
	// leading dot removed.
	host string
	// port restricts the entry to one port; empty matches any port.
	port string
	// ip is set for an IP literal entry.
	ip net.IP
	// network is set for a CIDR entry.
	network *net.IPNet
}

// parseNoProxy parses a comma-separated no-proxy list. Blank entries are
// ignored, "*" bypasses the proxy for every host, a leading dot is accepted
// on domain entries, and IP literals and CIDR blocks are matched by address
// rather than by name.
func parseNoProxy(list string) noProxy {
	var np noProxy
	for _, raw := range strings.Split(list, ",") {
		entry := strings.ToLower(strings.TrimSpace(raw))
		if entry == "" {
			continue
		}
		if entry == "*" {
			np.all = true
			continue
		}
		if _, network, err := net.ParseCIDR(entry); err == nil {
			np.entries = append(np.entries, noProxyEntry{network: network})
			continue
		}
		host, port := splitNoProxyHostPort(entry)
		if strings.HasPrefix(host, "*.") {
			host = host[1:]
		}
		host = strings.TrimPrefix(host, ".")
		if host == "" {
			continue
		}
		if ip := net.ParseIP(host); ip != nil {
			np.entries = append(np.entries, noProxyEntry{ip: ip, port: port})
			continue
		}
		np.entries = append(np.entries, noProxyEntry{host: host, port: port})
	}
	return np
}

// splitNoProxyHostPort splits an optional port from a no-proxy entry. Unlike
// net.SplitHostPort it tolerates an entry without a port, and it accepts both
// "[::1]:3128" and a bare IPv6 literal.
func splitNoProxyHostPort(entry string) (host, port string) {
	if h, p, err := net.SplitHostPort(entry); err == nil {
		return h, p
	}
	return strings.Trim(entry, "[]"), ""
}

// matches reports whether u bypasses the proxy. A domain entry matches the
// domain itself and every subdomain, an IP entry must match exactly (a
// suffix comparison would let "127.0.0.1" match "10.127.0.0.1"), and a CIDR
// entry matches any address in the network. An entry with a port only matches
// requests to that port, using the scheme's default when the URL omits it.
func (np noProxy) matches(u *url.URL) bool {
	if np.all {
		return true
	}

	host := strings.ToLower(u.Hostname())
	if host == "" {
		return false
	}
	port := u.Port()
	if port == "" {
		switch u.Scheme {
		case "https":
			port = "443"
		default:
			port = "80"
		}
	}

	hostIP := net.ParseIP(host)
	for _, entry := range np.entries {
		if entry.port != "" && entry.port != port {
			continue
		}
		switch {
		case entry.network != nil:
			if hostIP != nil && entry.network.Contains(hostIP) {
				return true
			}
		case entry.ip != nil:
			if hostIP != nil && entry.ip.Equal(hostIP) {
				return true
			}
		case host == entry.host || strings.HasSuffix(host, "."+entry.host):
			return true
		}
	}
	return false
}

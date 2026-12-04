package collector

import (
	"reflect"
	"testing"
	"time"

	httpapi "github.com/redhatinsights/rhc/internal/http"
	"github.com/redhatinsights/rhc/internal/rhcconf"
)

// TestNewServiceConfig verifies that every field of rhc's effective
// configuration that the upload client needs reaches ServiceConfig, the proxy
// included.
func TestNewServiceConfig(t *testing.T) {
	cfg := &rhcconf.Config{
		Proxy: rhcconf.Proxy{
			URI:      "http://proxy.example.com:3128",
			User:     "proxyuser",
			Password: "proxypass",
			NoProxy:  "localhost,.internal.example.com",
			Source:   rhcconf.SourceRHSMConf,
		},
		InsightsIngress: rhcconf.Endpoint{
			URI:       "https://satellite.example.com/redhat_access/r/insights/platform/ingress/v1/upload",
			CAPath:    "/etc/pki/consumer/ca.pem",
			TLSVerify: false,
			Source:    rhcconf.SourceRHCConf,
		},
		HTTPTimeouts: httpapi.Timeouts{
			Connect: 30 * time.Second,
			Request: 180 * time.Second,
			Idle:    120 * time.Second,
		},
	}

	want := ServiceConfig{
		URL:        cfg.InsightsIngress.URI,
		CACertPath: cfg.InsightsIngress.CAPath,
		TLSVerify:  cfg.InsightsIngress.TLSVerify,
		Timeouts:   cfg.HTTPTimeouts,
		Proxy: httpapi.Proxy{
			URI:      "http://proxy.example.com:3128",
			User:     "proxyuser",
			Password: "proxypass",
			NoProxy:  "localhost,.internal.example.com",
		},
	}

	if got := NewServiceConfig(cfg); !reflect.DeepEqual(got, want) {
		t.Errorf("NewServiceConfig() = %+v, want %+v", got, want)
	}
}

// TestNewServiceConfigNoProxy verifies an unconfigured proxy stays empty, so
// the upload client keeps net/http's environment behavior.
func TestNewServiceConfigNoProxy(t *testing.T) {
	cfg := &rhcconf.Config{
		InsightsIngress: rhcconf.Endpoint{URI: "https://cert.console.redhat.com/api/ingress/v1/upload", TLSVerify: true},
	}

	got := NewServiceConfig(cfg)
	if got.Proxy != (httpapi.Proxy{}) {
		t.Errorf("Proxy = %+v, want the zero value", got.Proxy)
	}
	if got.URL != cfg.InsightsIngress.URI {
		t.Errorf("URL = %q, want %q", got.URL, cfg.InsightsIngress.URI)
	}
	if !got.TLSVerify {
		t.Error("TLSVerify = false, want true")
	}
}

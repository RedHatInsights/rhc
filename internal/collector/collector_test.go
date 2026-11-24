package collector

import (
	"fmt"
	"io/fs"
	"os"
	"os/user"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
)

// stringPtr returns a pointer to the given string value
func stringPtr(s string) *string {
	return &s
}

func TestNewConfig(t *testing.T) {
	tests := []struct {
		description string
		input       *configDto
		id          string
		want        Config
		wantError   string
	}{
		{
			description: "valid config",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test valid config",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.valid.config.service",
					Timer:   "rhc-collector-test.valid.config.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.valid.config",
			want: Config{
				ID:                 "test.valid.config",
				Name:               "Test valid config",
				IsAnalyticsFeature: true,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "rhc-collector-test.valid.config.service",
				Timer:              "rhc-collector-test.valid.config.timer",
			},
		},
		{
			description: "custom systemd unit names",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test custom units",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "insights-core.service",
					Timer:   "insights-core.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.custom.units",
			want: Config{
				ID:                 "test.custom.units",
				Name:               "Test custom units",
				IsAnalyticsFeature: true,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "insights-core.service",
				Timer:              "insights-core.timer",
			},
		},
		{
			description: "no user defined",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test no user defined",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.no.user.defined.service",
					Timer:   "rhc-collector-test.no.user.defined.timer",
				},
				Ingress: &ingressDto{
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.no.user.defined",
			want: Config{
				ID:                 "test.no.user.defined",
				Name:               "Test no user defined",
				IsAnalyticsFeature: true,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "rhc-collector-test.no.user.defined.service",
				Timer:              "rhc-collector-test.no.user.defined.timer",
			},
		},
		{
			description: "no group defined",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test no group defined",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.no.group.defined.service",
					Timer:   "rhc-collector-test.no.group.defined.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.no.group.defined",
			want: Config{
				ID:                 "test.no.group.defined",
				Name:               "Test no group defined",
				IsAnalyticsFeature: true,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "rhc-collector-test.no.group.defined.service",
				Timer:              "rhc-collector-test.no.group.defined.timer",
			},
		},
		{
			description: "nil feature field",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test nil feature",
					Feature: nil,
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.nil.feature.service",
					Timer:   "rhc-collector-test.nil.feature.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.nil.feature",
			want: Config{
				ID:                 "test.nil.feature",
				Name:               "Test nil feature",
				IsAnalyticsFeature: false,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "rhc-collector-test.nil.feature.service",
				Timer:              "rhc-collector-test.nil.feature.timer",
			},
		},
		{
			description: "non-analytics feature",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test non-analytics feature",
					Feature: stringPtr("monitoring"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.non.analytics.feature.service",
					Timer:   "rhc-collector-test.non.analytics.feature.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id: "test.non.analytics.feature",
			want: Config{
				ID:                 "test.non.analytics.feature",
				Name:               "Test non-analytics feature",
				IsAnalyticsFeature: false,
				User:               "root",
				Group:              "root",
				ContentType:        "application/vnd.redhat.advisor.collection",
				Service:            "rhc-collector-test.non.analytics.feature.service",
				Timer:              "rhc-collector-test.non.analytics.feature.timer",
			},
		},
		{
			description: "empty config",
			input:       &configDto{},
			id:          "test.empty.config",
			wantError:   "invalid config: meta section is required",
		},
		{
			description: "missing meta section",
			input: &configDto{
				Meta: nil,
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.meta",
			wantError: "invalid config: meta section is required",
		},
		{
			description: "missing meta name",
			input: &configDto{
				Meta: &metaDto{
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.meta.name",
			wantError: "invalid config: meta.name is required",
		},
		{
			description: "missing meta type",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing meta type",
					Feature: stringPtr("analytics"),
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.meta.type",
			wantError: "invalid config: meta.type must be 'ingress'",
		},
		{
			description: "missing systemd section",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing systemd section",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.systemd",
			wantError: "invalid config: systemd section is required",
		},
		{
			description: "missing systemd service",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing systemd service",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Timer: "rhc-collector-test.missing.systemd.service.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.systemd.service",
			wantError: "invalid config: systemd.service: name is required",
		},
		{
			description: "missing systemd timer",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing systemd timer",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.missing.systemd.timer.service",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.missing.systemd.timer",
			wantError: "invalid config: systemd.timer: name is required",
		},
		{
			description: "invalid systemd service suffix",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test invalid systemd service suffix",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "insights-core.timer",
					Timer:   "insights-core.timer",
				},
				Ingress: &ingressDto{
					User:        stringPtr("root"),
					Group:       stringPtr("root"),
					ContentType: "application/vnd.redhat.advisor.collection",
				},
			},
			id:        "test.invalid.systemd.service.suffix",
			wantError: "invalid config: systemd.service: must end with \".service\"",
		},
		{
			description: "missing ingress section",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing ingress section",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.missing.ingress.service",
					Timer:   "rhc-collector-test.missing.ingress.timer",
				},
			},
			id:        "test.missing.ingress",
			wantError: "invalid config: ingress section is required",
		},
		{
			description: "missing ingress content_type",
			input: &configDto{
				Meta: &metaDto{
					Name:    "Test missing ingress content_type",
					Feature: stringPtr("analytics"),
					Type:    stringPtr("ingress"),
				},
				Systemd: &systemdDto{
					Service: "rhc-collector-test.missing.ingress.content_type.service",
					Timer:   "rhc-collector-test.missing.ingress.content_type.timer",
				},
				Ingress: &ingressDto{
					User:  stringPtr("root"),
					Group: stringPtr("root"),
				},
			},
			id:        "test.missing.ingress.content_type",
			wantError: "invalid config: ingress.content_type is required",
		},
	}

	for _, test := range tests {
		t.Run(test.description, func(t *testing.T) {
			got, err := newConfig(test.id, test.input)

			if test.wantError != "" {
				if err == nil || err.Error() != test.wantError {
					t.Errorf("Expected error %q, got %v", test.wantError, err)
				}
			} else {
				if err != nil {
					t.Errorf("newConfig(%q, %v) got unexpected error: %v", test.id, test.input, err)
				}
				if !cmp.Equal(got, test.want) {
					t.Errorf("newConfig(%v) = %v; want %v", test.input, got, test.want)
				}
			}
		})
	}
}

func TestValidateUnitName(t *testing.T) {
	tests := []struct {
		name      string
		unitName  string
		suffix    string
		wantError string
	}{
		{
			name:     "valid service",
			unitName: "rhc-collector-insights.service",
			suffix:   ".service",
		},
		{
			name:     "valid timer",
			unitName: "rhc-collector-insights.timer",
			suffix:   ".timer",
		},
		{
			name:     "valid service with instance",
			unitName: "rhc-collector@instance.service",
			suffix:   ".service",
		},
		{
			name:     "valid timer with empty instance",
			unitName: "rhc-collector@.timer",
			suffix:   ".timer",
		},
		{
			name:     "valid name with allowed special characters",
			unitName: "some:unit_name-123.service",
			suffix:   ".service",
		},
		{
			name:      "empty name",
			unitName:  "",
			suffix:    ".service",
			wantError: "name is required",
		},
		{
			name:      "exceeds 255 characters",
			unitName:  strings.Repeat("a", 248) + ".service",
			suffix:    ".service",
			wantError: "exceeds 255 characters",
		},
		{
			name:      "wrong suffix service expected",
			unitName:  "insights-core.timer",
			suffix:    ".service",
			wantError: `must end with ".service"`,
		},
		{
			name:      "wrong suffix timer expected",
			unitName:  "insights-core.service",
			suffix:    ".timer",
			wantError: `must end with ".timer"`,
		},
		{
			name:      "invalid characters",
			unitName:  "rhc collector!.service",
			suffix:    ".service",
			wantError: `"rhc collector!.service" is not a valid systemd unit name`,
		},
		{
			name:      "starts with @",
			unitName:  "@instance.service",
			suffix:    ".service",
			wantError: `"@instance.service" is not a valid systemd unit name`,
		},
		{
			name:      "multiple @ symbols",
			unitName:  "rhc@inst@test.timer",
			suffix:    ".timer",
			wantError: `"rhc@inst@test.timer" is not a valid systemd unit name`,
		},
		{
			name:      "only suffix",
			unitName:  ".service",
			suffix:    ".service",
			wantError: `".service" is not a valid systemd unit name`,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			err := validateUnitName(tt.unitName, tt.suffix)
			if tt.wantError == "" {
				if err != nil {
					t.Errorf("validateUnitName(%q, %q) unexpected error: %v", tt.unitName, tt.suffix, err)
				}
				return
			}
			if err == nil || err.Error() != tt.wantError {
				t.Errorf("validateUnitName(%q, %q) error = %v, want %q", tt.unitName, tt.suffix, err, tt.wantError)
			}
		})
	}
}

func TestParseConfigFromContent(t *testing.T) {
	tests := []struct {
		description string
		content     string
		id          string
		want        Config
		wantError   string
	}{
		{
			description: "valid TOML content",
			content: `
  [meta]
  name = "Test Config"
  feature = "analytics"
  type = "ingress"

  [systemd]
  service = "rhc-collector-test.config.service"
  timer = "rhc-collector-test.config.timer"

  [ingress]
  user = "root"
  group = "root"
  content_type = "application/test"
  `,
			id: "test.config",
			want: Config{
				ID:                 "test.config",
				Name:               "Test Config",
				IsAnalyticsFeature: true,
				User:               "root",
				Group:              "root",
				ContentType:        "application/test",
				Service:            "rhc-collector-test.config.service",
				Timer:              "rhc-collector-test.config.timer",
			},
		},
		{
			description: "invalid TOML syntax",
			content: `
[meta]
name = "Test Invalid TOML syntax
feature = "analytics"
type = "ingress"

[ingress]
user = "root"
group = "root"
content_type = "application/test"
`,
			id:        "test.invalid.toml",
			wantError: "toml: line 3 (last key \"meta.name\"): strings cannot contain newlines",
		},
	}

	for _, test := range tests {
		t.Run(test.description, func(t *testing.T) {
			got, err := parseConfigFromContent(test.content, test.id)

			if test.wantError != "" {
				if err == nil || err.Error() != test.wantError {
					t.Errorf("Expected error %q, got %v", test.wantError, err)
				}
			} else {
				if err != nil {
					t.Errorf("parseConfigFromContent(%q, %q) got unexpected error: %v", test.content, test.id, err)
				}
				if !cmp.Equal(got, test.want) {
					t.Errorf("parseConfigFromContent(%q) = %v; want %v", test.content, got, test.want)
				}
			}
		})
	}
}

type mockDirEntry struct {
	name  string
	isDir bool
}

func (m mockDirEntry) Name() string               { return m.name }
func (m mockDirEntry) IsDir() bool                { return m.isDir }
func (m mockDirEntry) Type() fs.FileMode          { return 0 }
func (m mockDirEntry) Info() (fs.FileInfo, error) { return nil, nil }

func TestGetCollectorConfigName(t *testing.T) {
	tests := []struct {
		name       string
		configFile mockDirEntry
		want       string
		wantError  string
	}{
		{
			name:       "valid toml file",
			configFile: mockDirEntry{name: "com.redhat.advisor.toml", isDir: false},
			want:       "com.redhat.advisor.toml",
			wantError:  "",
		},
		{
			name:       "directory with toml extension",
			configFile: mockDirEntry{name: "com.directory.toml", isDir: true},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/com.directory.toml",
		},
		{
			name:       "file without json extension",
			configFile: mockDirEntry{name: "com.config.json", isDir: false},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/com.config.json",
		},
		{
			name:       "file with toml in name but different extension",
			configFile: mockDirEntry{name: "com.config.toml.bak", isDir: false},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/com.config.toml.bak",
		},
		{
			name:       "file ending with toml but no dot",
			configFile: mockDirEntry{name: "configtoml", isDir: false},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/configtoml",
		},
		{
			name:       "directory without extension",
			configFile: mockDirEntry{name: "config.directory", isDir: true},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/config.directory",
		},
		{
			name:       "file starting with uppercase character",
			configFile: mockDirEntry{name: "Config.toml", isDir: false},
			want:       "Config.toml",
			wantError:  "",
		},
		{
			name:       "case sensitivity - uppercase extension",
			configFile: mockDirEntry{name: "config.TOML", isDir: false},
			want:       "",
			wantError:  "invalid config file /usr/lib/rhc/collectors/config.TOML",
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got, err := getConfigFilename(test.configFile)

			if test.wantError != "" {
				if err == nil {
					t.Errorf("getCollectorConfigName() expected error but got none")
					return
				}
				if !strings.Contains(err.Error(), test.wantError) {
					t.Errorf("getCollectorConfigName() error = %v, want error containing %q", err, test.wantError)
				}
				if got != test.want {
					t.Errorf("getCollectorConfigName() = %q, want %q", got, test.want)
				}
			} else {
				if err != nil {
					t.Errorf("getCollectorConfigName() unexpected error: %v", err)
				}
				if got != test.want {
					t.Errorf("getCollectorConfigName() = %q, want %q", got, test.want)
				}
			}
		})
	}
}

func createTestDirWithFiles(t *testing.T, files map[string]string) string {
	testDir := filepath.Join(t.TempDir(), "testdata")
	if err := os.Mkdir(testDir, 0755); err != nil {
		t.Fatalf("Failed to create test directory: %v", err)
	}

	for filePath, content := range files {
		fullPath := filepath.Join(testDir, filePath)
		dir := filepath.Dir(fullPath)
		if err := os.MkdirAll(dir, 0755); err != nil {
			t.Fatalf("Failed to create directory %s: %v", dir, err)
		}
		if err := os.WriteFile(fullPath, []byte(content), 0644); err != nil {
			t.Fatalf("Failed to create test file %s: %v", fullPath, err)
		}
	}

	return testDir
}

func TestCreateArchive(t *testing.T) {
	t.Run("successful archive creation", func(t *testing.T) {
		testDir := createTestDirWithFiles(t, map[string]string{
			"file1.txt":        "content of file 1",
			"file2.txt":        "content of file 2",
			"subdir/file3.txt": "content of file 3",
		})
		outputDir := t.TempDir()
		archiveName := "test.tar.xz"

		archivePath, err := createArchive(archiveName, testDir, outputDir)

		if err != nil {
			t.Errorf("createArchive() unexpected error: %v", err)
		}

		if _, err := os.Stat(archivePath); os.IsNotExist(err) {
			t.Errorf("createArchive() archive file does not exist at path: %s", archivePath)
		}
	})

	t.Run("nonexistent source directory", func(t *testing.T) {
		tempDir := t.TempDir()
		archiveName := "test.tar.xz"
		nonexistentDir := filepath.Join(tempDir, "nonexistent")

		_, err := createArchive(archiveName, nonexistentDir, tempDir)

		if err == nil {
			t.Error("createArchive() expected error for nonexistent directory")
		}
	})

	t.Run("invalid archive path", func(t *testing.T) {
		testDir := createTestDirWithFiles(t, map[string]string{"test.txt": "test"})
		// Use a nonexistent directory as an output dir to cause failure
		nonexistentOutputDir := "/nonexistent/path"
		archiveName := "test.tar.xz"

		_, err := createArchive(archiveName, testDir, nonexistentOutputDir)

		if err == nil {
			t.Error("createArchive() expected error for nonexistent output directory")
		}
	})

	t.Run("empty directory", func(t *testing.T) {
		testDir := createTestDirWithFiles(t, nil)
		outputDir := t.TempDir()
		archiveName := "empty.tar.xz"

		archivePath, err := createArchive(archiveName, testDir, outputDir)

		if err != nil {
			t.Errorf("createArchive() unexpected error for empty directory: %v", err)
		}

		if _, err := os.Stat(archivePath); os.IsNotExist(err) {
			t.Errorf("createArchive() archive file does not exist at path: %s", archivePath)
		}
	})
}

func TestNewTimer(t *testing.T) {
	tests := []struct {
		description string
		id          string
		timerData   string
		want        Timer
		wantError   string
	}{
		{
			description: "valid timer data",
			id:          "test.collector",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.collector",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "valid timer with non-zero exit code",
			id:          "test.collector.error",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 1
				}
			}`,
			want: Timer{
				ID:           "test.collector.error",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     1,
			},
		},
		{
			description: "valid timer with successful upload event",
			id:          "test.collector.upload",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				},
				"last_upload": {
					"timestamp": 1609462830,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:             "test.collector.upload",
				LastStarted:    time.Unix(1609459200, 0),
				LastFinished:   time.Unix(1609462800, 0),
				ExitCode:       0,
				LastUploaded:   time.Unix(1609462830, 0),
				UploadExitCode: 0,
			},
		},
		{
			description: "valid timer with failed upload event",
			id:          "test.collector.upload_error",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				},
				"last_upload": {
					"timestamp": 1609462830,
					"exit_code": 1
				}
			}`,
			want: Timer{
				ID:             "test.collector.upload_error",
				LastStarted:    time.Unix(1609459200, 0),
				LastFinished:   time.Unix(1609462800, 0),
				ExitCode:       0,
				LastUploaded:   time.Unix(1609462830, 0),
				UploadExitCode: 1,
			},
		},
		{
			description: "timer data without upload event",
			id:          "test.collector.no_upload",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.collector.no_upload",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "invalid JSON",
			id:          "test.invalid",
			timerData:   `{"last_started": {"timestamp": 1609459200`,
			wantError:   "unexpected end of JSON input",
		},
		{
			description: "missing last_started",
			id:          "test.missing.started",
			timerData: `{
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.missing.started",
				LastStarted:  time.Time{}, // Zero value
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "missing last_finished",
			id:          "test.missing.finished",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				}
			}`,
			want: Timer{
				ID:           "test.missing.finished",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Time{}, // Zero value
				ExitCode:     0,
			},
		},
		{
			description: "empty JSON object",
			id:          "test.empty",
			timerData:   "{}",
			want: Timer{
				ID:           "test.empty",
				LastStarted:  time.Time{}, // Zero value
				LastFinished: time.Time{}, // Zero value
				ExitCode:     0,
			},
		},
		{
			description: "missing timestamp in last_started",
			id:          "test.missing.started.timestamp",
			timerData: `{
				"last_started": {
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.missing.started.timestamp",
				LastStarted:  time.Unix(0, 0),
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "missing timestamp in last_finished",
			id:          "test.missing.finished.timestamp",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"exit_code": 1
				}
			}`,
			want: Timer{
				ID:           "test.missing.finished.timestamp",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Unix(0, 0),
				ExitCode:     1,
			},
		},
		{
			description: "negative timestamp in last_started",
			id:          "test.negative.started.timestamp",
			timerData: `{
				"last_started": {
					"timestamp": -1000
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.negative.started.timestamp",
				LastStarted:  time.Unix(-1000, 0),
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "negative timestamp in last_finished",
			id:          "test.negative.finished.timestamp",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": -5000,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.negative.finished.timestamp",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Unix(-5000, 0),
				ExitCode:     0,
			},
		},
		{
			description: "invalid timestamp type in last_started",
			id:          "test.invalid.started.timestamp.type",
			timerData: `{
				"last_started": {
					"timestamp": "invalid"
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			wantError: "last_started.timestamp of type int64",
		},
		{
			description: "invalid timestamp type in last_finished",
			id:          "test.invalid.finished.timestamp.type",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": "invalid",
					"exit_code": 0
				}
			}`,
			wantError: "last_finished.timestamp of type int64",
		},
		{
			description: "invalid exit_code type in last_finished",
			id:          "test.invalid.finished.exit_code.type",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": "invalid"
				}
			}`,
			wantError: "last_finished.exit_code of type int",
		},
		{
			description: "null last_started event object",
			id:          "test.null.started",
			timerData: `{
				"last_started": null,
				"last_finished": {
					"timestamp": 1609462800,
					"exit_code": 0
				}
			}`,
			want: Timer{
				ID:           "test.null.started",
				LastStarted:  time.Time{}, // Zero value
				LastFinished: time.Unix(1609462800, 0),
				ExitCode:     0,
			},
		},
		{
			description: "null last_finished event object",
			id:          "test.null.finished",
			timerData: `{
				"last_started": {
					"timestamp": 1609459200
				},
				"last_finished": null
			}`,
			want: Timer{
				ID:           "test.null.finished",
				LastStarted:  time.Unix(1609459200, 0),
				LastFinished: time.Time{}, // Zero value
				ExitCode:     0,
			},
		},
	}

	for _, test := range tests {
		t.Run(test.description, func(t *testing.T) {
			got, err := newTimer(test.id, []byte(test.timerData))

			if test.wantError != "" {
				if err == nil {
					t.Errorf("newTimer() expected error but got none")
					return
				}
				if !strings.Contains(err.Error(), test.wantError) {
					t.Errorf("newTimer() error = %v, want error containing %q", err, test.wantError)
				}
			} else {
				if err != nil {
					t.Errorf("newTimer(%q, %q) got unexpected error: %v", test.id, test.timerData, err)
				}
				if !cmp.Equal(got, test.want) {
					t.Errorf("newTimer() = %v; want %v", got, test.want)
				}
			}
		})
	}
}

func TestGetConfigRejectsInvalidID(t *testing.T) {
	_, err := GetConfig("invalid-collector-id")
	const want = `invalid collector ID "invalid-collector-id"`
	if err == nil || err.Error() != want {
		t.Errorf("GetConfig() error = %v, want %q", err, want)
	}
}

// useTempTimerDir points the timer cache at a temporary directory, so that
// cache writes in tests never touch the system cache.
func useTempTimerDir(t *testing.T) {
	t.Helper()
	original := timerDir
	timerDir = t.TempDir()
	t.Cleanup(func() { timerDir = original })
}

// TestRecordResults verifies that recording one timer cache event keeps the
// event recorded by the other writer. A run that fails before uploading must not
// drop the last upload status, otherwise it becomes indistinguishable from a
// collector that was never uploaded.
func TestRecordResults(t *testing.T) {
	seed := Timer{
		LastStarted:    time.Unix(1609459200, 0),
		LastFinished:   time.Unix(1609462800, 0),
		ExitCode:       3,
		LastUploaded:   time.Unix(1609462830, 0),
		UploadExitCode: 1,
	}
	ran := Timer{
		LastStarted:  time.Unix(1609545600, 0),
		LastFinished: time.Unix(1609549200, 0),
		ExitCode:     1,
	}
	uploaded := Timer{LastUploaded: time.Unix(1609545600, 0), UploadExitCode: 0}

	tests := []struct {
		description string
		seed        *Timer
		record      func(id string) error
		want        Timer
	}{
		{
			description: "run result keeps the last upload",
			seed:        &seed,
			record: func(id string) error {
				return RecordRunResult(id, ran.LastStarted, ran.LastFinished, ran.ExitCode)
			},
			want: Timer{
				LastStarted:    ran.LastStarted,
				LastFinished:   ran.LastFinished,
				ExitCode:       ran.ExitCode,
				LastUploaded:   seed.LastUploaded,
				UploadExitCode: seed.UploadExitCode,
			},
		},
		{
			description: "upload result keeps the run timing",
			seed:        &seed,
			record: func(id string) error {
				return RecordUploadResult(id, uploaded.LastUploaded, uploaded.UploadExitCode)
			},
			want: Timer{
				LastStarted:    seed.LastStarted,
				LastFinished:   seed.LastFinished,
				ExitCode:       seed.ExitCode,
				LastUploaded:   uploaded.LastUploaded,
				UploadExitCode: 0,
			},
		},
		{
			description: "run result without a cache file",
			record: func(id string) error {
				return RecordRunResult(id, ran.LastStarted, ran.LastFinished, ran.ExitCode)
			},
			want: ran,
		},
		{
			description: "upload result without a cache file",
			record: func(id string) error {
				return RecordUploadResult(id, uploaded.LastUploaded, uploaded.UploadExitCode)
			},
			want: uploaded,
		},
	}

	for _, test := range tests {
		t.Run(test.description, func(t *testing.T) {
			useTempTimerDir(t)
			if test.seed != nil {
				if err := writeTimerCache("test.collector", *test.seed); err != nil {
					t.Fatalf("failed to seed timer cache: %v", err)
				}
			}
			if err := test.record("test.collector"); err != nil {
				t.Fatalf("recording the event returned an unexpected error: %v", err)
			}
			got, err := ReadTimerCache("test.collector")
			if err != nil {
				t.Fatalf("failed to read timer cache: %v", err)
			}
			test.want.ID = "test.collector"
			if diff := cmp.Diff(test.want, *got); diff != "" {
				t.Errorf("timer cache mismatch (-want +got):\n%s", diff)
			}
		})
	}

	t.Run("corrupted cache file is overwritten", func(t *testing.T) {
		useTempTimerDir(t)
		cacheFile := filepath.Join(timerDir, "test.collector.json")
		if err := os.WriteFile(cacheFile, []byte("{not json"), 0644); err != nil {
			t.Fatalf("failed to write corrupted timer cache: %v", err)
		}
		if err := RecordRunResult("test.collector", ran.LastStarted, ran.LastFinished, ran.ExitCode); err != nil {
			t.Fatalf("recording the event returned an unexpected error: %v", err)
		}
		got, err := ReadTimerCache("test.collector")
		if err != nil {
			t.Fatalf("failed to read timer cache: %v", err)
		}
		want := ran
		want.ID = "test.collector"
		if diff := cmp.Diff(want, *got); diff != "" {
			t.Errorf("timer cache mismatch (-want +got):\n%s", diff)
		}
	})

	t.Run("invalid collector ID", func(t *testing.T) {
		if err := RecordRunResult("invalid..id", time.Now(), time.Now(), 0); err == nil {
			t.Error("RecordRunResult() expected error for invalid collector ID")
		}
		if err := RecordUploadResult("invalid..id", time.Now(), 0); err == nil {
			t.Error("RecordUploadResult() expected error for invalid collector ID")
		}
	})
}

// TestUpdateTimerCacheSerializesWriters verifies that recording an event holds
// the per-collector lock for the whole read-modify-write cycle. Two overlapping
// writers would otherwise be able to write back the events they read before the
// other one recorded its own, dropping that event.
func TestUpdateTimerCacheSerializesWriters(t *testing.T) {
	useTempTimerDir(t)

	unlock, err := lockTimerCache("test.collector")
	if err != nil {
		t.Fatalf("lockTimerCache() returned an unexpected error: %v", err)
	}

	written := make(chan error, 1)
	started := make(chan struct{})
	go func() {
		close(started)
		written <- RecordRunResult("test.collector", time.Unix(1609549200, 0), time.Unix(1609549200, 0), 0)
	}()
	<-started

	select {
	case err := <-written:
		unlock()
		t.Fatalf("RecordRunResult() completed while the timer cache was locked: %v", err)
	case <-time.After(100 * time.Millisecond):
	}

	unlock()

	select {
	case err := <-written:
		if err != nil {
			t.Fatalf("RecordRunResult() returned an unexpected error: %v", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("RecordRunResult() did not finish after the timer cache was unlocked")
	}

	got, err := ReadTimerCache("test.collector")
	if err != nil {
		t.Fatalf("failed to read timer cache: %v", err)
	}
	if got.LastFinished.IsZero() {
		t.Error("the run result was not recorded in the timer cache")
	}
}

// TestWriteTimerCacheLeavesNoTemporaryFile verifies that the cache file is
// replaced without leaving the temporary file used for the atomic replacement
// behind.
func TestWriteTimerCacheLeavesNoTemporaryFile(t *testing.T) {
	useTempTimerDir(t)

	if err := writeTimerCache("test.collector", Timer{}); err != nil {
		t.Fatalf("writeTimerCache() returned an unexpected error: %v", err)
	}

	entries, err := os.ReadDir(timerDir)
	if err != nil {
		t.Fatalf("failed to read timer cache directory: %v", err)
	}
	var names []string
	for _, entry := range entries {
		names = append(names, entry.Name())
	}
	if diff := cmp.Diff([]string{"test.collector.json"}, names); diff != "" {
		t.Errorf("unexpected files in the timer cache directory (-want +got):\n%s", diff)
	}
}

// TestWriteTimerCacheHonoursUmask verifies that the mode of the cache file
// follows the umask the collector runs with. The shipped service unit sets
// UMask=0077, so the requested 0644 has to end up as 0600 there; widening it
// with an explicit chmod would make the cache world-readable again.
func TestWriteTimerCacheHonoursUmask(t *testing.T) {
	useTempTimerDir(t)

	previous := syscall.Umask(0o077)
	t.Cleanup(func() { syscall.Umask(previous) })

	if err := writeTimerCache("test.collector", Timer{}); err != nil {
		t.Fatalf("writeTimerCache() returned an unexpected error: %v", err)
	}

	fileInfo, err := os.Stat(filepath.Join(timerDir, "test.collector.json"))
	if err != nil {
		t.Fatalf("failed to stat timer cache file: %v", err)
	}
	if got := fileInfo.Mode().Perm(); got != 0o600 {
		t.Errorf("timer cache file mode = %#o, want %#o", got, 0o600)
	}
}

func TestValidateID(t *testing.T) {
	valid := [5]string{"com.redhat", "com.redhat.advisor", "org.example.collector.v1", "a.b", "v1.example2.collector3"}
	for _, id := range valid {
		t.Run("valid_"+id, func(t *testing.T) {
			gotId, err := ValidateID(id)
			if err != nil {
				t.Errorf("validateCollectorID(%q) got unexpected error: %v", id, err)
			}
			if id != gotId {
				t.Errorf("validateCollectorID(%q) = %q; want %q", id, gotId, id)
			}
		})
	}

	invalid := [13]string{
		"", "...", "org", "single.", "two..dots", "com.red-hat.advisor", ".invalid.id",
		"Com.RedHat.Advisor", "com.red_hat.advisor", "com.red@hat.advisor", "com.red hat.advisor",
		"/absolute/path/com.redhat.advisor", "relativepath/com.redhat.id",
	}
	for _, id := range invalid {
		t.Run("invalid_"+id, func(t *testing.T) {
			gotId, err := ValidateID(id)
			if err == nil {
				t.Errorf("validateCollectorID(%q) expected error but got none", id)
			}
			if gotId != "" {
				t.Errorf("validateCollectorID(%q) = %q; want empty string", id, gotId)
			}
		})
	}
}

func TestResolveUserGroupAttr(t *testing.T) {
	mockLookupUser := func(uid, username string) UserLookupFunc {
		return func(name string) (*user.User, error) {
			if name == username {
				return &user.User{Uid: uid, Username: username}, nil
			}
			return nil, fmt.Errorf("user %q not found", name)
		}
	}

	mockLookupGroup := func(gid, groupname string) GroupLookupFunc {
		return func(name string) (*user.Group, error) {
			if name == groupname {
				return &user.Group{Gid: gid, Name: groupname}, nil
			}
			return nil, fmt.Errorf("group %q not found", name)
		}
	}

	t.Run("valid user and group", func(t *testing.T) {
		attr, err := ResolveUserGroupAttr(
			"testuser", "testgroup",
			mockLookupUser("1000", "testuser"),
			mockLookupGroup("1000", "testgroup"),
		)
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if attr.Credential.Uid != 1000 {
			t.Errorf("UID = %d, want 1000", attr.Credential.Uid)
		}
		if attr.Credential.Gid != 1000 {
			t.Errorf("GID = %d, want 1000", attr.Credential.Gid)
		}
	})

	t.Run("root user and group", func(t *testing.T) {
		attr, err := ResolveUserGroupAttr(
			"root", "root",
			mockLookupUser("0", "root"),
			mockLookupGroup("0", "root"),
		)
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if attr.Credential.Uid != 0 {
			t.Errorf("UID = %d, want 0", attr.Credential.Uid)
		}
		if attr.Credential.Gid != 0 {
			t.Errorf("GID = %d, want 0", attr.Credential.Gid)
		}
	})

	t.Run("user lookup failure", func(t *testing.T) {
		_, err := ResolveUserGroupAttr(
			"nonexistent", "testgroup",
			mockLookupUser("1000", "testuser"),
			mockLookupGroup("1000", "testgroup"),
		)
		if err == nil {
			t.Fatal("expected error for nonexistent user")
		}
		if !strings.Contains(err.Error(), "failed to look up user") {
			t.Errorf("error = %v, want error containing %q", err, "failed to look up user")
		}
	})

	t.Run("group lookup failure", func(t *testing.T) {
		_, err := ResolveUserGroupAttr(
			"testuser", "nonexistent",
			mockLookupUser("1000", "testuser"),
			mockLookupGroup("1000", "testgroup"),
		)
		if err == nil {
			t.Fatal("expected error for nonexistent group")
		}
		if !strings.Contains(err.Error(), "failed to look up group") {
			t.Errorf("error = %v, want error containing %q", err, "failed to look up group")
		}
	})

	t.Run("invalid UID", func(t *testing.T) {
		badUserLookup := func(name string) (*user.User, error) {
			return &user.User{Uid: "notanumber", Username: name}, nil
		}
		_, err := ResolveUserGroupAttr(
			"testuser", "testgroup",
			badUserLookup,
			mockLookupGroup("1000", "testgroup"),
		)
		if err == nil {
			t.Fatal("expected error for invalid UID")
		}
		if !strings.Contains(err.Error(), "failed to parse UID") {
			t.Errorf("error = %v, want error containing %q", err, "failed to parse UID")
		}
	})

	t.Run("invalid GID", func(t *testing.T) {
		badGroupLookup := func(name string) (*user.Group, error) {
			return &user.Group{Gid: "notanumber", Name: name}, nil
		}
		_, err := ResolveUserGroupAttr(
			"testuser", "testgroup",
			mockLookupUser("1000", "testuser"),
			badGroupLookup,
		)
		if err == nil {
			t.Fatal("expected error for invalid GID")
		}
		if !strings.Contains(err.Error(), "failed to parse GID") {
			t.Errorf("error = %v, want error containing %q", err, "failed to parse GID")
		}
	})
}

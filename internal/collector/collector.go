package collector

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/BurntSushi/toml"
	"github.com/redhatinsights/rhc/internal/systemd"
)

// UserLookupFunc is a function that looks up a user by username.
type UserLookupFunc func(string) (*user.User, error)

// GroupLookupFunc is a function that looks up a group by name.
type GroupLookupFunc func(string) (*user.Group, error)

// ConfigDir is the default directory path where collector configuration files are stored.
const ConfigDir = "/usr/lib/rhc/collectors/"

// TimerDir is the default directory path where information about collectors execution are stored.
const TimerDir = "/var/cache/rhc/collectors/"

// timerDir is the directory used to read and write timer caches. It defaults to
// TimerDir and is a variable only so that tests can point it at a temporary
// directory instead of the system cache.
var timerDir = TimerDir

const defaultMetaType = "ingress"
const defaultUser = "root"
const defaultGroup = "root"
const compactTimestamp = "20060102150405.000"

// Config represents the configuration for a collector instance.
type Config struct {
	// ID is the unique identifier for the collector.
	ID string
	// Name is the human-readable name of the collector.
	Name string
	// IsAnalyticsFeature indicates whether collector provides analytics functionality.
	IsAnalyticsFeature bool
	// User specifies the system user under which the collector should run.
	User string
	// Group specifies the system group under which the collector should run.
	Group string
	// ContentType is used by rhc when it uploads the data archive to Ingress.
	ContentType string
	// Service is the systemd service unit name for this collector.
	Service string
	// Timer is the systemd timer unit name for this collector.
	Timer string
}

// configDto represents the structure of a TOML configuration file for parsing.
type configDto struct {
	Meta    *metaDto    `toml:"meta"`
	Systemd *systemdDto `toml:"systemd"`
	Ingress *ingressDto `toml:"ingress"`
}

// metaDto represents the metadata section of a TOML configuration file.
type metaDto struct {
	Name    string  `toml:"name"`
	Feature *string `toml:"feature,omitempty"`
	Type    *string `toml:"type"`
}

// systemdDto represents the systemd section of a TOML configuration file.
type systemdDto struct {
	Service string `toml:"service"`
	Timer   string `toml:"timer"`
}

// ingressDto represents the ingress section of a TOML configuration file.
type ingressDto struct {
	User        *string `toml:"user,omitempty"`
	Group       *string `toml:"group,omitempty"`
	ContentType string  `toml:"content_type"`
}

// Timer represents the execution timing information for a collector.
type Timer struct {
	// ID is the unique identifier for the collector.
	ID string
	// LastStarted is the timestamp when the collector was last started.
	LastStarted time.Time
	// LastFinished is the timestamp when the collector last finished execution.
	LastFinished time.Time
	// ExitCode is the exit code from the last execution (0 indicates success).
	ExitCode int
	// LastUploaded is the timestamp of the last upload attempt. It is the zero
	// value when no upload has been recorded yet.
	LastUploaded time.Time
	// UploadExitCode is the exit code of the last upload attempt (0 indicates success).
	UploadExitCode int
}

// startedEventDto represents a collector start event for JSON serialization.
type startedEventDto struct {
	Timestamp int64 `json:"timestamp"`
}

// finishedEventDto represents a collector finish event for JSON serialization.
type finishedEventDto struct {
	Timestamp int64 `json:"timestamp"`
	ExitCode  int   `json:"exit_code"`
}

// timerDto represents the complete timer data structure for JSON serialization.
type timerDto struct {
	LastStarted  *startedEventDto  `json:"last_started"`
	LastFinished *finishedEventDto `json:"last_finished"`
	LastUpload   *uploadEventDto   `json:"last_upload"`
}

// uploadEventDto represents a collector upload event for JSON serialization.
type uploadEventDto struct {
	Timestamp int64 `json:"timestamp"`
	ExitCode  int   `json:"exit_code"`
}

// GetArchive generates an archive filename, creates a compressed archive
// from the sourceDir in the outputDir, and returns the path to the created archive.
// The outputDir must already exist.
func GetArchive(sourceDir, outputDir string) (string, error) {
	if outputDir == "" {
		return "", fmt.Errorf("output directory is empty")
	}
	archiveTimestamp := strings.ReplaceAll(time.Now().Format(compactTimestamp), ".", "")
	archiveName := "rhc-collector-" + archiveTimestamp + ".tar.xz"
	archivePath, err := createArchive(archiveName, filepath.Clean(sourceDir), filepath.Clean(outputDir))
	if err != nil {
		return "", err
	}
	return archivePath, nil
}

// ListCollectorIDs returns the IDs of available collectors by listing TOML files
// in ConfigDir without parsing their contents.
func ListCollectorIDs() ([]string, error) {
	configFiles, err := os.ReadDir(ConfigDir)
	if err != nil {
		return nil, err
	}

	var collectors []string
	for _, configFile := range configFiles {
		if isFileToml(configFile) {
			collectors = append(collectors, strings.TrimSuffix(configFile.Name(), ".toml"))
		}
	}

	return collectors, nil
}

// GetCollectors returns list of available collectors from valid TOML files in ConfigDir.
func GetCollectors() ([]string, error) {
	configFiles, err := os.ReadDir(ConfigDir)
	if err != nil {
		return nil, err
	}

	var collectors []string
	for _, configFile := range configFiles {
		configName, err := getConfigFilename(configFile)
		if err != nil {
			slog.Warn("Failed to load config", "error", err)
		} else {
			collectorId := strings.TrimSuffix(configName, ".toml")
			if _, err = GetConfig(collectorId); err != nil {
				slog.Warn("Failed to load config", "file", configName, "error", err)
			} else {
				collectors = append(collectors, collectorId)
			}
		}
	}

	return collectors, nil
}

// GetConfig validates the collector ID and retrieves its configuration.
func GetConfig(id string) (Config, error) {
	id, err := ValidateID(id)
	if err != nil {
		return Config{}, err
	}
	return loadConfigFromFile(id)
}

// ReadTimerCache loads timer data from the cache for the specified collector ID.
func ReadTimerCache(id string) (*Timer, error) {
	id, err := ValidateID(id)
	if err != nil {
		return nil, err
	}
	timer, err := loadTimerFromFile(id)
	if err != nil {
		return nil, err
	}
	return &timer, nil
}

// writeTimerCache saves timer data to the cache for the specified collector ID.
// It replaces the cache file unconditionally and does not lock it, so it must
// only be called from updateTimerCache, which serializes the read-modify-write
// cycle of concurrent runs of the same collector.
func writeTimerCache(id string, timer Timer) error {
	id, err := ValidateID(id)
	if err != nil {
		return err
	}
	dto := timerDto{}
	if !timer.LastStarted.IsZero() {
		dto.LastStarted = &startedEventDto{
			Timestamp: timer.LastStarted.Unix(),
		}
	}
	if !timer.LastFinished.IsZero() {
		dto.LastFinished = &finishedEventDto{
			Timestamp: timer.LastFinished.Unix(),
			ExitCode:  timer.ExitCode,
		}
	}
	if !timer.LastUploaded.IsZero() {
		dto.LastUpload = &uploadEventDto{
			Timestamp: timer.LastUploaded.Unix(),
			ExitCode:  timer.UploadExitCode,
		}
	}
	return writeTimerToFile(id, dto)
}

// RecordUploadResult stores the outcome of an upload attempt in the timer cache
// without disturbing the collection timing data already recorded there.
// A missing cache file is not considered an error, the upload result is then
// written as the only known event.
func RecordUploadResult(id string, uploadedAt time.Time, exitCode int) error {
	return updateTimerCache(id, func(timer *Timer) {
		timer.LastUploaded = uploadedAt
		timer.UploadExitCode = exitCode
	})
}

// RecordRunResult stores the outcome of a collection run in the timer cache
// without disturbing the upload data recorded by a previous run. The last
// upload attempt stays visible in "rhc collector info" until a new upload
// result replaces it, even when the run fails before it can attempt an upload.
// A missing cache file is not considered an error, the run result is then
// written as the only known event.
func RecordRunResult(id string, started, finished time.Time, exitCode int) error {
	return updateTimerCache(id, func(timer *Timer) {
		timer.LastStarted = started
		timer.LastFinished = finished
		timer.ExitCode = exitCode
	})
}

// updateTimerCache applies update to the timer cache of the given collector and
// writes the result back. Reading the existing cache first keeps events recorded
// by other writers (a collection run, an upload attempt) from being dropped.
// The read and the following write are serialized per collector, so a manual
// run that overlaps a timer run cannot write back the events it read before the
// other run recorded its own.
// A cache file that is missing or cannot be parsed is not considered an error,
// update is then applied to an empty timer and the file is overwritten.
func updateTimerCache(id string, update func(timer *Timer)) error {
	id, err := ValidateID(id)
	if err != nil {
		return err
	}
	unlock, err := lockTimerCache(id)
	if err != nil {
		return fmt.Errorf("failed to lock timer cache: %w", err)
	}
	defer unlock()
	timer, err := loadTimerFromFile(id)
	if err != nil && !os.IsNotExist(err) {
		// A cache file that cannot be parsed would otherwise make every
		// following update fail, start from an empty timer and overwrite it.
		slog.Warn("Failed to read timer cache, overwriting it", "id", id, "error", err)
	}
	timer.ID = id
	update(&timer)
	return writeTimerCache(id, timer)
}

// lockTimerCache takes an exclusive lock for the given collector, so that
// concurrent runs of the same collector cannot interleave their read-modify-write
// cycles on the timer cache and drop each other's events. It returns the
// function releasing the lock.
//
// The lock is held on a separate lock file: readers of the cache do not lock and
// are protected against partially written data by the atomic replacement in
// writeTimerToFile instead. The lock file is never removed, removing it would
// let two runs lock different files.
func lockTimerCache(id string) (func(), error) {
	err := os.MkdirAll(timerDir, 0755)
	if err != nil {
		slog.Debug("Failed to create timer cache directory", "error", err)
		return nil, err
	}
	lockFile, err := os.OpenFile(filepath.Join(timerDir, id+".lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		slog.Debug("Failed to open timer cache lock file", "id", id, "error", err)
		return nil, err
	}
	err = syscall.Flock(int(lockFile.Fd()), syscall.LOCK_EX)
	if err != nil {
		_ = lockFile.Close()
		slog.Debug("Failed to lock timer cache", "id", id, "error", err)
		return nil, err
	}
	return func() {
		// Closing the descriptor releases the lock.
		_ = lockFile.Close()
	}, nil
}

// ValidateID validates and sanitizes a collector ID.
// Returns the sanitized ID and an error if validation fails.
func ValidateID(id string) (string, error) {
	re := regexp.MustCompile(`^[a-z0-9]+\.[a-z0-9]+(\.[a-z0-9]+)*$`)
	if !re.MatchString(id) {
		slog.Debug("Invalid collector ID", "id", id)
		return "", fmt.Errorf("invalid collector ID %q", id)
	}
	return filepath.Base(id), nil
}

// ResolveUserGroupAttr resolves a username and group name into a syscall.SysProcAttr
// suitable for setting on exec.Cmd to run a process as the specified user and group.
func ResolveUserGroupAttr(username, groupname string, lookupUser UserLookupFunc, lookupGroup GroupLookupFunc) (*syscall.SysProcAttr, error) {
	slog.Debug("resolving user and group for collector execution", "user", username, "group", groupname)

	u, err := lookupUser(username)
	if err != nil {
		return nil, fmt.Errorf("failed to look up user %q: %w", username, err)
	}
	uid, err := strconv.ParseUint(u.Uid, 10, 32)
	if err != nil {
		return nil, fmt.Errorf("failed to parse UID %q: %w", u.Uid, err)
	}

	g, err := lookupGroup(groupname)
	if err != nil {
		return nil, fmt.Errorf("failed to look up group %q: %w", groupname, err)
	}
	gid, err := strconv.ParseUint(g.Gid, 10, 32)
	if err != nil {
		return nil, fmt.Errorf("failed to parse GID %q: %w", g.Gid, err)
	}

	return &syscall.SysProcAttr{
		Credential: &syscall.Credential{
			Uid: uint32(uid),
			Gid: uint32(gid),
		},
	}, nil
}

// writeTimerToFile marshals a timerDto to JSON and writes it to the cache file.
// The file is replaced atomically, so a concurrent reader (for example
// "rhc collector info") either sees the previous content or the new one, never
// a partially written file.
// Returns an error if JSON marshaling fails or the file cannot be written.
func writeTimerToFile(id string, dto timerDto) error {
	jsonData, err := json.Marshal(dto)
	if err != nil {
		return err
	}
	err = os.MkdirAll(timerDir, 0755)
	if err != nil {
		slog.Debug("Failed to create timer cache directory", "error", err)
		return err
	}
	// The temporary file has to live in the cache directory itself, os.Rename
	// is only atomic within one filesystem. It is opened with the mode of the
	// cache file rather than with os.CreateTemp, whose 0600 has to be widened
	// by a chmod, which would ignore the umask the collector runs with: the
	// shipped service unit sets UMask=0077, so the cache file is expected to
	// end up as 0600 there and 0644 when run manually from a shell.
	// A fixed name is safe, writers of the same collector are serialized by the
	// lock taken in updateTimerCache.
	tmpPath := filepath.Join(timerDir, id+".json.tmp")
	tmpFile, err := os.OpenFile(tmpPath, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0644)
	if err != nil {
		slog.Debug("Failed to create temporary timer cache file", "id", id, "error", err)
		return err
	}
	// Removing an already renamed file fails, the error is of no interest here.
	defer func() { _ = os.Remove(tmpPath) }()
	_, err = tmpFile.Write(jsonData)
	if err != nil {
		_ = tmpFile.Close()
		slog.Debug("Failed to write temporary timer cache file", "id", id, "error", err)
		return err
	}
	err = tmpFile.Close()
	if err != nil {
		slog.Debug("Failed to close temporary timer cache file", "id", id, "error", err)
		return err
	}
	err = os.Rename(tmpPath, filepath.Join(timerDir, id+".json"))
	if err != nil {
		slog.Debug("Failed to replace timer cache", "id", id, "error", err)
		return err
	}
	return nil
}

// loadTimerFromFile reads timer data from the cache file and converts it to a Timer struct.
// Returns an error if the file cannot be read or the timer data is invalid.
func loadTimerFromFile(id string) (Timer, error) {
	timerData, err := os.ReadFile(filepath.Join(timerDir, id+".json"))
	if err != nil {
		return Timer{}, err
	}
	timer, err := newTimer(id, timerData)
	return timer, err
}

// newTimer creates a Timer struct from JSON timer data.
// Returns an error if the JSON data cannot be unmarshalled.
func newTimer(id string, timerData []byte) (Timer, error) {
	var t timerDto
	if err := json.Unmarshal(timerData, &t); err != nil {
		return Timer{}, err
	}

	timer := Timer{ID: id}
	if t.LastStarted != nil {
		timer.LastStarted = time.Unix(t.LastStarted.Timestamp, 0)
	}
	if t.LastFinished != nil {
		timer.LastFinished = time.Unix(t.LastFinished.Timestamp, 0)
		timer.ExitCode = t.LastFinished.ExitCode
	}
	// last_upload is absent in cache files written before upload status was
	// recorded, those simply report no upload attempt.
	if t.LastUpload != nil {
		timer.LastUploaded = time.Unix(t.LastUpload.Timestamp, 0)
		timer.UploadExitCode = t.LastUpload.ExitCode
	}
	return timer, nil
}

// createArchive compresses a directory into an xz-compressed tar archive.
// Returns an error if the tar command fails.
func createArchive(archiveName, sourceDir, outputDir string) (string, error) {
	archivePath := filepath.Join(outputDir, archiveName)
	cmd := exec.Command("tar", "--create", "--xz", "--file", archivePath, "--directory", sourceDir, ".")
	stdoutStderr, err := cmd.CombinedOutput()
	if err != nil {
		slog.Debug("tar command failed", "output", string(stdoutStderr))
		return "", fmt.Errorf("failed to create archive: %v", err)
	}
	if len(stdoutStderr) > 0 {
		slog.Info("tar command", "output", string(stdoutStderr))
	}
	return archivePath, nil
}

// getConfigFilename returns the filename if the file entry is a valid TOML configuration file.
// Returns an error if the entry is not a regular file with a .toml extension.
func getConfigFilename(configFile os.DirEntry) (string, error) {
	if isFileToml(configFile) {
		return configFile.Name(), nil
	}
	return "", fmt.Errorf("invalid config file %v", filepath.Join(ConfigDir, configFile.Name()))
}

// isFileToml returns true if the file entry is a regular file with a .toml extension.
func isFileToml(file os.DirEntry) bool {
	return !file.IsDir() && strings.HasSuffix(file.Name(), ".toml")
}

// parseConfigFromContent parses TOML content directly from a string into a Config.
func parseConfigFromContent(content string, id string) (Config, error) {
	var c *configDto
	_, err := toml.Decode(content, &c)
	if err != nil {
		return Config{}, err
	}
	return newConfig(id, c)
}

// loadConfigFromFile loads a collector configuration file from the ConfigDir directory.
// Returns an error if the file cannot be decoded.
func loadConfigFromFile(id string) (Config, error) {
	var c *configDto
	_, err := toml.DecodeFile(ConfigDir+id+".toml", &c)
	if err != nil {
		return Config{}, err
	}
	config, err := newConfig(id, c)
	return config, err
}

// newConfig creates a Config instance from a configDto and validates required fields.
// Returns an error if any required field is missing or is invalid.
func newConfig(id string, dto *configDto) (Config, error) {
	if dto.Meta == nil {
		return Config{}, fmt.Errorf("invalid config: meta section is required")
	}
	if dto.Meta.Name == "" {
		return Config{}, fmt.Errorf("invalid config: meta.name is required")
	}
	if dto.Meta.Type == nil || *dto.Meta.Type != defaultMetaType {
		return Config{}, fmt.Errorf("invalid config: meta.type must be '%s'", defaultMetaType)
	}

	if dto.Systemd == nil {
		return Config{}, fmt.Errorf("invalid config: systemd section is required")
	}
	if err := validateUnitName(dto.Systemd.Service, ".service"); err != nil {
		return Config{}, fmt.Errorf("invalid config: systemd.service: %w", err)
	}
	if err := validateUnitName(dto.Systemd.Timer, ".timer"); err != nil {
		return Config{}, fmt.Errorf("invalid config: systemd.timer: %w", err)
	}

	if dto.Ingress == nil {
		return Config{}, fmt.Errorf("invalid config: ingress section is required")
	}
	var user string
	if dto.Ingress.User != nil {
		user = *dto.Ingress.User
	} else {
		user = defaultUser
	}
	var group string
	if dto.Ingress.Group != nil {
		group = *dto.Ingress.Group
	} else {
		group = defaultGroup
	}
	if dto.Ingress.ContentType == "" {
		return Config{}, fmt.Errorf("invalid config: ingress.content_type is required")
	}

	// Emit debug log message if meta.feature is present but not 'analytics'
	if dto.Meta.Feature != nil && *dto.Meta.Feature != "analytics" {
		slog.Debug("Unsupported collector config feature value ignored", "feature", *dto.Meta.Feature, "supported", "analytics")
	}

	return Config{
		ID:                 id,
		Name:               dto.Meta.Name,
		IsAnalyticsFeature: dto.Meta.Feature != nil && *dto.Meta.Feature == "analytics",
		User:               user,
		Group:              group,
		ContentType:        dto.Ingress.ContentType,
		Service:            dto.Systemd.Service,
		Timer:              dto.Systemd.Timer,
	}, nil
}

// validateUnitName checks that name is a non-empty systemd unit name with the expected
// type suffix (.service or .timer), at most 255 characters, per systemd.unit(5).
func validateUnitName(name, suffix string) error {
	if name == "" {
		return fmt.Errorf("name is required")
	}
	if len(name) > 255 {
		return fmt.Errorf("exceeds 255 characters")
	}
	if !strings.HasSuffix(name, suffix) {
		return fmt.Errorf("must end with %q", suffix)
	}
	if !systemd.IsValidUnitName(name) {
		return fmt.Errorf("%q is not a valid systemd unit name", name)
	}
	return nil
}

// ValidateCollectorAndConnect checks systemd availability and loads the validated
// collector configuration before connecting for timer operations.
// Returns the systemd connection, the collector config, and any validation errors.
func ValidateCollectorAndConnect(collectorID string) (*systemd.Conn, Config, error) {
	validatedID, err := ValidateID(collectorID)
	if err != nil {
		return nil, Config{}, fmt.Errorf("collector %s: %w", collectorID, err)
	}

	if !systemd.IsSystemdAvailable() {
		return nil, Config{}, fmt.Errorf("automatic execution requires systemd, which is not present in your environment")
	}

	config, err := GetConfig(validatedID)
	if err != nil {
		return nil, Config{}, fmt.Errorf("collector %s: %w", collectorID, err)
	}

	ctxSystemd := context.Background()
	conn, err := systemd.NewConnectionContext(ctxSystemd, systemd.ConnectionTypeSystem)
	if err != nil {
		return nil, Config{}, fmt.Errorf("failed to connect to systemd: %w", err)
	}

	return conn, config, nil
}

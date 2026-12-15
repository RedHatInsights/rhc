Feature: The Varlink interface com.redhat.rhsm.testing.content.profile
  The Varlink interface com.redhat.rhsm.testing.content.profile provides
  methods for gathering the combined package profile (the list of installed
  RPM packages and the list of enabled repositories) and uploading it to
  the candlepin server. The Send() method reports the result of
  the upload. The candlepin server has to support the combined
  profile upload, otherwise the ProfileNotSupported error is raised.

  Scenario: Send() method raises error on unregistered system
    Given system is not registered
    When varlink method is called and error is expected
      | method | interface                               | arguments |
      | Send   | com.redhat.rhsm.testing.content.profile | '{}'      |
    Then varlink error is raised
      """
      com.redhat.rhsm.testing.content.profile.SystemNotRegistered
      """


  Scenario: Send() method succeeds on registered system
    Given system is registered against candlepin server
    When varlink method is called
      | method | interface                               | arguments |
      | Send   | com.redhat.rhsm.testing.content.profile | '{}'      |
    Then varlink method returns
      """
      {"result": {}}
      """


  Scenario: Send() method succeeds on registered system with metadata
    Given system is registered against candlepin server
    When varlink method is called
      | method | interface                               | arguments                             |
      | Send   | com.redhat.rhsm.testing.content.profile | '{"metadata": {"user_agent": "foo"}}' |
    Then varlink method returns
      """
      {"result": {}}
      """

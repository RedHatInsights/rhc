from rhc_selinux import avc_skips_for_test


def test_known_rhsmcertd_avcs_are_skipped():
    """
    :id: 5b0824bd-2509-4685-a8f3-84af700669b9
    :title: Verify known rhsmcertd AVCs are skipped
    :description:
        Verifies that the SELinux AVC skip list used by the integration test
        suite contains the known rhsmcertd denial for the
        'system_u:system_r:rhsmcertd_t:s0' subject.
    """
    expected = {
        "fields": {
            "subj": "system_u:system_r:rhsmcertd_t:s0",
        }
    }

    assert expected in avc_skips_for_test("test_any_rhc_case")


def test_known_rhel10_auditctl_avc_is_skipped():
    """
    :id: 14332fbd-b14e-4149-b42c-eed032fe4019
    :title: Verify known RHEL 10 auditctl AVC is skipped
    :description:
        Verifies that the SELinux AVC skip list used by the integration test
        suite contains the known RHEL 10 auditctl denial for the
        'system_u:system_r:auditctl_t:s0' subject reading 'auditd_log_t'.
    """
    expected = {
        "fields": {
            "subj": "system_u:system_r:auditctl_t:s0",
            "permission": "read",
            "obj": "system_u:object_r:auditd_log_t:s0",
        }
    }

    assert expected in avc_skips_for_test("test_any_rhc_case")

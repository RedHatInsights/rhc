"""
:casecomponent: rhc
:requirement: RHSS-291300
:subsystemteam: rhel-sst-csi-client-tools
:caseautomation: Automated
:upstream: Yes
"""

import subprocess
import pytest

MAN_PAGES = [
    (7, "com.redhat.rhc"),
    (5, "rhc-collector"),
    (8, "rhc-collector"),
    (8, "rhc-configure"),
]


@pytest.mark.parametrize("section, page", MAN_PAGES)
def test_man_page_is_installed(section, page):
    """
    :id: 0728e81a-07c9-4edf-9bdc-5a87cd8be9da
    :title: Verify man pages are installed
    :parametrized: yes
    :description:
        Check the man pages shipped in the rhc RPM are placed
        on the filesystem and can be found by man.
    :tags:
    :steps:
        1.  Run `man <section> <page>` for every man page shipped by rhc.
    :expectedresults:
        1.  The man command exits with status 0 and prints the page.
    """

    output = subprocess.check_output(["man", str(section), page]).decode("utf-8")
    assert output

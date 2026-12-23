#!/bin/bash
set -euxo pipefail

RHC_VERSION="0.3.19"
BREW_BASE="https://download-01.beak-001.prod.iad2.dc.redhat.com/brewroot/vol/rhel-10/packages/rhc/${RHC_VERSION}/1.el10/x86_64"

RHC_RPM="${BREW_BASE}/rhc-${RHC_VERSION}-1.el10.x86_64.rpm"
RHC_SERVER_RPM="${BREW_BASE}/rhc-server-${RHC_VERSION}-1.el10.x86_64.rpm"

echo "Installing RHC ${RHC_VERSION} from Brew"

dnf install -y \
    "${RHC_RPM}" \
    "${RHC_SERVER_RPM}"

echo "Verifying installed packages"

rpm -q rhc rhc-server
rhc --version

EXPECTED="rhc-${RHC_VERSION}-1.el10.x86_64"
ACTUAL=$(rpm -q rhc)

if [[ "${ACTUAL}" != "${EXPECTED}" ]]; then
    echo "ERROR: Expected ${EXPECTED}, found ${ACTUAL}"
    exit 1
fi

echo "Brew RHC installation successful"


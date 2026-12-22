#!/bin/bash
set -euo pipefail

BREW_BUILD="rhc-0.3.19-1.el10"

echo "Installing RHC from Brew build: ${BREW_BUILD}"

# Install the RPMs from the specified Brew build here.

rpm -q rhc
rhc --version

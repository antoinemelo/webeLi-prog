#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"$base/TECd" --installer-menu
printf '%s\n' 'TECd est installé pour votre compte. Ouvrez Applications et cherchez TECd.'

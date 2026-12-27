#!/usr/bin/env bash
#
#    __                          __
#   / /____ ___ ____  ___  ___ _/ /       This script is provided to you by https://github.com/tegonal/cohiva
#  / __/ -_) _ `/ _ \/ _ \/ _ `/ /        Copyright 2024 Tegonal Genossenschaft <info@tegonal.com>
#  \__/\__/\_, /\___/_//_/\_,_/_/         It is licensed under GNU Affero General Public License v3
#         /___/                           Please report bugs and contribute back your improvements
#
#                                         Version: v1.6.0-SNAPSHOT
###################################
set -euo pipefail
shopt -s inherit_errexit || { echo >&2 "ERROR: inherit_errexit requires bash version >=4.4" && exit 1; }
unset CDPATH

if ! [[ -v scriptsDir ]]; then
	scriptsDir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" >/dev/null && pwd 2>/dev/null)"
	readonly scriptsDir
	source "$scriptsDir/dirs.source.sh"
fi
sourceOnce "$dir_of_tegonal_scripts/qa/run-shellcheck.sh"

function customRunShellcheck() {
	local -r djangoDir="$projectDir/django"
	local -r pwaDir="$projectDir/pwa"
	# shellcheck disable=SC2034   # is passed by name to runShellcheck
	local -ra dirs=("$scriptsDir" "$djangoDir" "$pwaDir")
	local -r sourcePath="$scriptsDir:$dir_of_tegonal_scripts"
	runShellcheck dirs "$sourcePath"

	runShellcheckPullHooks "$scriptsDir/../.gt"
}

${__SOURCED__:+return}
customRunShellcheck "$@"

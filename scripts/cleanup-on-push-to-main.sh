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
fi
source "$scriptsDir/dirs.source.sh"
sourceOnce "$dir_of_tegonal_scripts/utility/log.sh"

function cleanupPython() {
	(
		logInfo "clean up python"
		cd "$projectDir"
		ruff --version || die "ruff not installed, please install it via 'pip install ruff==0.12.10' or 'uv tool install ruff@0.12.10'"
		ruff check --fix-only || die "ruff check --fix-only failed"
		ruff format || die "ruff format failed"
		logSuccess "Cleaned up Python code"
	)
}

function cleanupPWA() {
	if [[ "$SKIP_PWA" != "false" && "$SKIP_PWA" != "0" ]]; then
		return
	fi
	(
		logInfo "clean up PWA"
		cd "$projectDir/pwa"
		printf "yarn version: "
		yarn --version || die "yarn not installed, please install it via 'npm install --global yarn'"
		yarn lint:fix || die "yarn lint:fix failed"
		yarn prettier:fix || die "yarn prettier:fix failed"
		logSuccess "Cleaned up PWA code"
	)
}

function cleanupOnPushToMain() {
	cleanupPython && echo " " &&
		cleanupPWA
}

${__SOURCED__:+return}
cleanupOnPushToMain "$@"

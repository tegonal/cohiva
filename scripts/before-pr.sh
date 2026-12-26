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
sourceOnce "$scriptsDir/check-help-callable.sh"
sourceOnce "$scriptsDir/cleanup-on-push-to-main.sh"
sourceOnce "$scriptsDir/run-shellcheck.sh"

function checkPython() {
	(
		logInfo "check python"
		cd "$projectDir"
		ruff check --ignore D
	)
}

function checkPWA() {
	if [[ "$SKIP_PWA" != "false" && "$SKIP_PWA" != "0" ]]; then
		return
	fi
	(
		logInfo "check PWA"
		cd "$projectDir/pwa"
		yarn build || die "yarn build failed"
		yarn lint || die "yarn lint failed"
		yarn prettier || die "prettier failed"
	)
}

function beforePr() {
	# using && because this function might be used on the left side of an ||
	customRunShellcheck && echo " " &&
		cleanupOnPushToMain && echo " " &&
		checkPython && echo " " &&
		checkPWA && echo " " &&
		customCheckHelpCallable
}

${__SOURCED__:+return}
beforePr "$@"

#!/usr/bin/env bash
#
#    __                          __
#   / /____ ___ ____  ___  ___ _/ /       This script is provided to you by https://github.com/tegonal/scripts
#  / __/ -_) _ `/ _ \/ _ \/ _ `/ /        Copyright 2022 Tegonal Genossenschaft <info@tegonal.com>
#  \__/\__/\_, /\___/_//_/\_,_/_/         It is licensed under Apache License 2.0
#         /___/                           Please report bugs and contribute back your improvements
#
#                                         Version: v1.6.0-SNAPSHOT
###################################
set -euo pipefail
shopt -s inherit_errexit || { echo >&2 "ERROR: inherit_errexit requires bash version >=4.4" && exit 1; }
unset CDPATH
COHIVA_VERSION="v1.6.0-SNAPSHOT"

if ! [[ -v scriptsDir ]]; then
	scriptsDir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" >/dev/null && pwd 2>/dev/null)"
	readonly scriptsDir
	source "$scriptsDir/dirs.source.sh"
fi
sourceOnce "$dir_of_tegonal_scripts/releasing/prepare-next-dev-cycle-template.sh"
sourceOnce "$scriptsDir/before-pr.sh"

function prepareNextDevCycle() {
	source "$dir_of_tegonal_scripts/releasing/params/prepare-next-dev-cycle-template.params.source.sh" || traceAndDie "could not source prepare-next-dev-cycle-template.params.source.sh"
	source "$dir_of_tegonal_scripts/releasing/params/prepare-next-dev-cycle-template.params-definition.source.sh" || traceAndDie "could not source prepare-next-dev-cycle-template.params-definition.source.sh"

	local -a prepareNextDevCycleTemplate_withExceptions=()
	arrDropTuplesByKey prepareNextDevCycleTemplateParams 3 prepareNextDevCycleTemplate_withExceptions \
		additionalPattern afterVersionUpdateHook
	local -ra prepareNextDevCycleTemplate_withExceptions

	# shellcheck disable=SC2034   # is passed by name to parseArguments
	local -ra params=(
		"${prepareNextDevCycleTemplate_withExceptions[@]}"
		additionalPattern "$additionalPatternParamPattern" "is ignored because the function itself overwrites it, still here as release.sh uses this argument indirectly."
	)

	parseArguments params "" "$COHIVA_VERSION" "$@" || return $?
	source "$dir_of_tegonal_scripts/releasing/params/prepare-next-dev-cycle-template.default-args.source.sh" || die "could not source prepare-next-dev-cycle-template.default-args.source.sh"
	exitIfNotAllArgumentsSet params "" "$COHIVA_VERSION"

	local -a prepareNextDevCycleTemplateArgs
	addLocalVarMatchingParamNamesToArgs prepareNextDevCycleTemplate_withExceptions prepareNextDevCycleTemplateArgs

	function prepare_next_afterVersionHook() {
		source "$dir_of_tegonal_scripts/releasing/params/after-version-update-hook.params.source.sh" || traceAndDie "could not source after-version-update-hook.params.source.sh"
		source "$dir_of_tegonal_scripts/releasing/params/after-version-update-hook.params-definition.source.sh" || traceAndDie "could not source after-version-update-hook.params-definition.source.sh"
		parseArguments afterVersionHookParams "" "$COHIVA_VERSION" "$@" || return $?
		exitIfNotAllArgumentsSet afterVersionHookParams "" "$COHIVA_VERSION"

		local -r devVersionWithoutLeadingV="${version:1}-SNAPSHOT"

		perl -0777 -i \
			-pe "s@(__version__ = )\"[^\"]+\"@\${1}\"$devVersionWithoutLeadingV\"@g;" \
			"$projectsRootDir/django/cohiva/version.py"

		find "$projectsRootDir/pwa" -maxdepth 1 -name "package*.json" | xargs perl -0777 -i \
			-pe "s@(\"version\": )\"[^\"]+\"@\${1}\"$devVersionWithoutLeadingV\"@g;"
	}

	# similar as in release.sh, you might need to update it there as well if you change something here
	local -r ownAdditionalPattern="(COHIVA_VERSION=['\"])[^'\"]+(['\"])"

	prepareNextDevCycleTemplate "${prepareNextDevCycleTemplateArgs[@]}" \
		"$additionalPatternParamPatternLong" "$ownAdditionalPattern" \
		"$afterVersionUpdateHookParamPatternLong" prepare_next_afterVersionHook
}

${__SOURCED__:+return}
prepareNextDevCycle "$@"

#!/usr/bin/env bash
#
#    __                          __
#   / /____ ___ ____  ___  ___ _/ /       This script is provided to you by https://github.com/tegonal/scripts
#  / __/ -_) _ `/ _ \/ _ \/ _ `/ /        Copyright 2022 Tegonal Genossenschaft <info@tegonal.com>
#  \__/\__/\_, /\___/_//_/\_,_/_/         It is licensed under European Union Public License v. 1.2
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
sourceOnce "$dir_of_github_commons/gt/pull-hook-functions.sh"
sourceOnce "$dir_of_tegonal_scripts/releasing/release-template.sh"
sourceOnce "$dir_of_tegonal_scripts/releasing/update-ref-in-repo-urls.sh"
sourceOnce "$scriptsDir/before-pr.sh"
sourceOnce "$scriptsDir/prepare-next-dev-cycle.sh"

function release() {
	source "$dir_of_tegonal_scripts/releasing/params/release.params.source.sh" || traceAndDie "could not source release.params.source.sh"
	source "$dir_of_tegonal_scripts/releasing/params/release.params-definition.source.sh" || traceAndDie "could not source release.params-definition.source.sh"
	parseArguments releaseParams "" "$COHIVA_VERSION" "$@" || return $?
	source "$dir_of_tegonal_scripts/releasing/params/release.default-args.source.sh" || die "could not source release.default-args.source.sh"
	exitIfNotAllArgumentsSet releaseParams "" "$COHIVA_VERSION"

	local -a releaseTemplateArgs
	addLocalVarMatchingParamNamesToArgs releaseTemplateParams releaseTemplateArgs

	function release_afterVersionHook() {
		source "$dir_of_tegonal_scripts/releasing/params/after-version-update-hook.params.source.sh" || traceAndDie "could not source after-version-update-hook.params.source.sh"
		source "$dir_of_tegonal_scripts/releasing/params/after-version-update-hook.params-definition.source.sh" || traceAndDie "could not source after-version-update-hook.params-definition.source.sh"
		parseArguments afterVersionHookParams "" "$COHIVA_VERSION" "$@" || return $?
		exitIfNotAllArgumentsSet afterVersionHookParams "" "$COHIVA_VERSION"

		local -r githubUrl="https://github.com/tegonal/cohiva"
		replaceTagInPullRequestTemplate "$projectsRootDir/.github/PULL_REQUEST_TEMPLATE.md" "$githubUrl" "$version" || die "could not fill the placeholders in PULL_REQUEST_TEMPLATE.md"

		local -r versionWithoutLeadingV="${version:1}"

		find ./ -type d -name node_modules -prune -o -type f -name "*.md" -print0 | while read -r -d $'\0' md; do
			updateRefInRepoUrls --repo-url "$githubUrl" --from-ref "$branch" --to-ref "$version" --file "$md" || die "could not update ref in repo urls for %s" "$md"
		done || return $?

		perl -0777 -i \
			-pe "s@(__version__ = )\"[^\"]+\"@\${1}\"$versionWithoutLeadingV\"@g;" \
			"$projectsRootDir/django/cohiva/version.py"

                perl -0777 -i \
                    -pe "s@(version = )\"[^\"]+\"@\${1}\"$versionWithoutLeadingV\"@g;" \
                    "$projectsRootDir/django/pyproject.toml"

		find "$projectsRootDir/pwa" -maxdepth 1 -name "package*.json" | xargs perl -0777 -i \
			-pe "s@(\"version\": )\"[^\"]+\"@\${1}\"$versionWithoutLeadingV\"@g;"
	}

	function release_releaseHook() {
		logInfo "releaseHook: nothing to do."
	}

	# similar as in prepare-next-dev-cycle.sh, you might need to update it there as well if you change something here
	local -r additionalPattern="(COHIVA_(?:LATEST_)?VERSION=['\"])[^'\"]+(['\"])"

	releaseTemplate \
			"${releaseTemplateArgs[@]}" \
			"$projectsRootDirParamPatternLong" "$projectDir" \
			"$additionalPatternParamPatternLong" "$additionalPattern" \
			"$afterVersionUpdateHookParamPatternLong" release_afterVersionHook \
			"$releaseHookParamPatternLong" release_releaseHook
}

${__SOURCED__:+return}
release "$@"

#!/usr/bin/env bash
#
#    __                          __
#   / /____ ___ ____  ___  ___ _/ /       This script is provided to you by https://github.com/tegonal/scripts
#  / __/ -_) _ `/ _ \/ _ \/ _ `/ /        Copyright 2022 Tegonal Genossenschaft <info@tegonal.com>
#  \__/\__/\_, /\___/_//_/\_,_/_/         It is licensed under Apache License 2.0
#         /___/                           Please report bugs and contribute back your improvements
#
#                                         Version: v6.0.0
#######  Description  #############
#
#  installs shellcheck v0.12.0 (linux.x86_64) into $HOME/.local/lib and sets up a symlink in $HOME/.local/bin
#
#######  Usage  ###################
#
#    # run the install-shellcheck.sh in your github/gitlab workflow
#    # for instance, assuming you fetched this file via gt and remote name is tegonal-scripts
#    # then in a github workflow you would have
#
#    jobs:
#      steps:
#        - name: install shellcheck
#          run: ./lib/tegonal-scripts/src/ci/install-shellcheck.sh
#        # and most likely as well
#        - name: run shellcheck
#          run: ./scripts/run-shellcheck.sh
#
###################################
set -euo pipefail
shopt -s inherit_errexit || { echo >&2 "please update to bash 5, see errors above" && exit 1; }
unset CDPATH

function logError() {
	local -r msg=$1
	shift 1 || traceAndDie "could not shift by 1"
	# shellcheck disable=SC2059
	printf >&2 "\033[0;31mERROR\033[0m: $msg\n" "$@"
}

function die() {
	logError "$@"
	exit 1
}

function main() {
	local currentDir tmpDir currentDirQuoted tmpDirQuoted shellcheckVersion tarFile expectedSha url
	currentDir=$(pwd)
	tmpDir=$(mktemp -d -t download-shellcheck-XXXXXXXXXX) || die "could not create a temp directory"
	currentDirQuoted=$(printf '%q' "$currentDir") || die "could not quote %s" "$currentDir"
	tmpDirQuoted=$(printf '%q' "$tmpDir") || die "could not quote %s" "$tmpDir"
	# shellcheck disable=SC2064	# we want to expand it here since the vars are local to main
	trap "cd $currentDirQuoted; rm -rf $tmpDirQuoted" EXIT
	cd "$tmpDir"
	shellcheckVersion="v0.12.0"
	tarFile="shellcheck-$shellcheckVersion.linux.x86_64.tar.xz"
	expectedSha="28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754 $tarFile"
	echo "$expectedSha" >"$tarFile.sha256"

	url="https://github.com/koalaman/shellcheck/releases/download/$shellcheckVersion/$tarFile"
	echo "going to download shellcheck $shellcheckVersion from: $url"
	if command -v curl >/dev/null; then
		curl --fail -L -O "$url" || die "could not download shellcheck"
	else
		# if curl does not exist, then we try it with wget
		wget --no-verbose "$url" || die "could not download shellcheck"
	fi
	sha256sum -c "$tarFile.sha256" || {
		local actualSha
		actualSha="$(sha256sum "$tarFile")"
		die "checksum did not match, aborting\nexpected:\n%s\ngiven   :\n%s\n" "$expectedSha" "$actualSha"
	}
	tar -xf "./$tarFile"
	chmod +x "./shellcheck-$shellcheckVersion/shellcheck" || die "could not make shellcheck executable"

	local shellcheckInTmp homeLocalBin homeLocalLib shellcheckInHomeLocalLib shellcheckBin
	shellcheckInTmp="$tmpDir/shellcheck-$shellcheckVersion"
	homeLocalBin="$HOME/.local/bin"
	homeLocalLib="$HOME/.local/lib"
	shellcheckInHomeLocalLib="$homeLocalLib/shellcheck-$shellcheckVersion"
	shellcheckBin="$homeLocalBin/shellcheck"

	mkdir -p "$homeLocalBin" || die "was not able to create the bin directory %s" "$homeLocalBin"

	if [[ -d "$shellcheckInHomeLocalLib" ]]; then
		echo "going to remove the existing installation in $shellcheckInHomeLocalLib"
		rm -r "$shellcheckInHomeLocalLib" || die "was not able to remove a previous installation in %s" "$shellcheckInHomeLocalLib"
	else
		mkdir -p "$homeLocalLib" || die "was not able to create the installation directory %s" "$homeLocalLib"
	fi
	mv "$shellcheckInTmp" "$shellcheckInHomeLocalLib"
	if [[ -f "$shellcheckBin" ]]; then
		rm "$shellcheckBin"
	fi
	ln -s "$shellcheckInHomeLocalLib/shellcheck" "$shellcheckBin"

	cd "$currentDir"

	local shellcheckPath shellcheckCurrentVersion
	shellcheckPath=$(command -v shellcheck)
	if [[ $shellcheckPath != "$shellcheckBin" ]]; then
		shellcheckCurrentVersion=$(shellcheck --version)
		logError "was able to install shellcheck in %s but \`command -v shellcheck\` returns another path:\n%s\nFollowing the output of \`shellcheck --version\`:\n%s" "$shellcheckBin" "$shellcheckPath" "$shellcheckCurrentVersion"
	else
		shellcheck --version
		printf "\033[0;32mSUCCESS\033[0m: installed shellcheck %s in %s\n" "$shellcheckVersion" "$homeLocalLib"
	fi
}

main "$@"

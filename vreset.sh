#!/bin/bash
IFS=
cd `dirname $0`


PYTHON=
for candidate in py.exe python3 python py; do
    # Check whether the candidate command exists on the path
    if [ -n "`type -t $candidate`" ]; then
        PYTHON=$candidate
        break
    fi
done

if [ -z "$PYTHON" ]; then
    echo "No candidate for python found on path"
    exit 1
fi

rm -rf venv/

$PYTHON -m venv venv

VENV_BIN=venv/bin
[ -d $VENV_BIN ] || VENV_BIN=venv/Scripts

$VENV_BIN/pip install --upgrade 'versionator>=0.0.10' 'ktpanda_modules'
$VENV_BIN/versionator --deps

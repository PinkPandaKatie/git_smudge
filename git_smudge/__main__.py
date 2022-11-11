#!/usr/bin/python3
# PYTHON_ARGCOMPLETE_OK

# git_smudge
#
# Copyright (C) 2022 Katie Rust (katie@ktpanda.org)
#
# Permission is hereby granted, free of charge, to any person obtaining
# a copy of this software and associated documentation files (the
# "Software"), to deal in the Software without restriction, including
# without limitation the rights to use, copy, modify, merge, publish,
# distribute, sublicense, and/or sell copies of the Software, and to
# permit persons to whom the Software is furnished to do so, subject to
# the following conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
# IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
# CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
# TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
# SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

import sys
import re
import time
import os
import argparse
import subprocess
import traceback
from pathlib import Path

import argcomplete

from . import VERSION


def main():
    p = argparse.ArgumentParser(prog='git_smudge', description=f'git_smudge version {VERSION}')
    #p.add_argument('files', nargs='*', help='files')
    p.add_argument('-V', '--version', action='version', version=f'%(prog)s {VERSION}')
    #p.add_argument('-v', '--verbose', action='store_true', help='Be more verbose')
    #p.add_argument('-', '--', help='')
    argcomplete.autocomplete(p, validator=lambda current_input, keyword_to_check_against: keyword_to_check_against.lower().startswith(current_input.lower()))
    #argcomplete.autocomplete(p)
    args = p.parse_args()

if __name__ == '__main__':
    main()

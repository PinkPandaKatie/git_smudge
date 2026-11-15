# git_smudge
#
# Copyright (C) 2026 Katie Rust (katie@ktpanda.org)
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

'''
git_smudge
==========

A filter driver for Git which cam make local changes to a repository.
'''

import sys
import re
import time
import os
import argparse
import subprocess
import traceback
import struct
import logging
from io import BytesIO
from pathlib import Path

from ktpanda.roundtrip_encoding import TextContent

filt_log = logging.getLogger('filters')

VERSION = "0.0.21"

class FileContent(TextContent):
    '''Represents the contents of a file being processed. Contains information on how to
    re-encode the contents back to binary.'''

    warn_inconsistent_line_endings = True

    def __init__(self, path, data, is_smudged=False):
        super().__init__(data)
        self.path = path
        self.is_smudged = is_smudged
        self.warned_line_endings = False

    @property
    def is_dos(self):
        return self.line_endings == 'dos'

    @classmethod
    def load(cls, path, is_smudged=False):
        return cls(path, path.read_bytes(), is_smudged)

    def copy(self):
        new = type(self)(self.path, None)
        new.set_from(self)
        return new

    def get_text(self):
        '''Retrieves the current text, converting it from binary if necessary'''
        text = super().get_text()

        if (self.line_endings == 'mixed'
            and self.warn_inconsistent_line_endings):
            filt_log.warning('%s has inconsistent line endings!', self.path)
            self.warn_inconsistent_line_endings = False

        return text

    def _smudge_check(self, filter):
        '''Run `smudge`, checking that `clean` properly restores the content'''
        if not filter.config.get('smudge_check_clean', True):
            filter.smudge(self)
            return

        new_content = self.copy()
        filter.smudge(new_content)

        check_content = new_content.copy()
        check_content.is_smudged = True
        filter.clean(check_content)
        #filt_log.debug('orig:  %r', self.text_data)
        #filt_log.debug('new:   %r', new_content.text_data)
        #filt_log.debug('clean: %r', check_content.text_data)
        if check_content == self:
            self.set_from(new_content)
            self.changed |= new_content.changed
        else:
            filt_log.warning(
                '%s: applying filter %r results in text that '
                'does not restore properly',
                self.path, filter)

    def smudge(self, filters):
        # Reverse any idempotent filters
        self.is_smudged = False

        for filter in reversed(filters):
            filter.clean(self)

        for filter in filters:
            self._smudge_check(filter)

        self.is_smudged = True

    def clean(self, filters):
        self.is_smudged = True

        for filter in reversed(filters):
            filter.clean(self)

        self.is_smudged = False

class GitFilter:
    args = None

    def __init__(self, config=None, name='', index=0, **kw):
        self.name = name
        self.index = index
        if config is None:
            config = {}
        self.config = config
        if kw:
            config.update(kw)

    def _set_from_config(self, **kw):
        pass

    def update_config(self):
        self._set_from_config(**self.config)

    def get_filters(self, path):
        return (self,)

    def clean(self, content):
        pass

    def smudge(self, content):
        pass

    def __repr__(self):
        params = ", ".join(f'{k}={v!r}' for k, v in self.config.items())
        return f'{type(self).__name__}({params})'

class FilterGenerator:
    def get_filters(self, path):
        return []

class ConfigDispatchFilter(FilterGenerator):
    def __init__(self, config):
        super().__init__()
        self.cfg = config

    def get_filters(self, path):
        return self.cfg.working_config.get_filters_for_path(path)

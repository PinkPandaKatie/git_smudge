# git_smudge.config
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
import os
import fnmatch
import subprocess
import logging

if sys.version_info < (3, 11):
    import tomli as tomllib
else:
    import tomllib

from pathlib import Path

from git_smudge import GitFilter, SimpleFilter, InsertLineFilter, CommentOutFilter

log = logging.getLogger('config')

MAX_FILTER_LIST = 5000

CONFIG_TEMPLATE = r'''
## Example configuration

## Define a simple filter that applies to all .c files except foo.c
# [filters.filter1]
# type = "Simple"
# search = "filter1"
# replace = "qwer"
# files = [ "*.c", "!foo.c" ]

## Define an insert filter that applies to all files in 'subdir/' except .txt files
# [filters.filter2]
# type = "InsertLine"
# after = 'filter2'
# insert = [ "test1", "test2" ]
# files = [ "subdir/*", "!*.txt" ]

## Define a multi-part filter that applies to all .js files in the project root
# [filters.filter3]
# files = "/*.js"
#
# [[filters.filter3.filters]]
# type = "InsertLine"
# after = 'old_call\(123, (.*)\)'
# insert = [ 'new_call(456, $1);']
#
# [[filters.filter3.filters]]
# type = "CommentOut"
# match = 'old_call\(123, (.*)\)'

# Add an extra match patterns
# [[rule]]
# filters = [ "filter1", "filter2" ]
# files = "!special.c"
#
# [[rule]]
# filters = "filter3"
# files  = "special.c"
'''

class CacheDict(dict):
    '''Works like `defaultdict`, except it passes the key to the factory function'''
    def __init__(self, factory):
        super().__init__()
        self.factory = factory

    def __missing__(self, key):
        r = self[key] = self.factory(key)
        return r

def run_git(cmd, check=True):
    return subprocess.run(
        ['git'] + cmd, stdout=subprocess.PIPE, check=check,
        encoding='utf8', errors='surrogateescape')

def get_path(relpath) -> Path:
    '''Return a `Path` object pointing to a file within the .git directory'''
    return Path(run_git(['rev-parse', '--git-path', relpath]).stdout.rstrip('\n'))

def _filter_list_json(lst):
    rtn = [(filt if isinstance(filt, str) else filt.config) for filt in lst]
    return rtn[0] if len(rtn) == 1 else rtn

def item_or_list(val):
    return val if isinstance(val, list) else [val]

class Pattern:
    def __init__(self, pat):
        self.dir_pattern, self.file_pattern = pat
        self.include_rules = []
        self.exclude_rules = []

class Rule:
    def __init__(self, filter_list, file_patterns):
        self.filter_list = filter_list
        self.file_patterns = file_patterns

class Config:
    def __init__(self, path):
        self.path = path
        self.filter_classes = {}
        self.named_filters = {}

        self.rule_patterns = {}

        for cls in (SimpleFilter, InsertLineFilter, CommentOutFilter):
            self.add_filter_class(cls)

    @classmethod
    def from_git(cls):
        return cls(get_path('git-smudge.config.toml'))

    def add_filter_class(self, cls):
        name = cls.__name__
        if name.endswith('Filter'):
            name = name[:-6]
        self.filter_classes[name.lower()] = cls

    def load(self):
        try:
            with self.path.open('rb') as fp:
                data = tomllib.load(fp)
        except FileNotFoundError:
            return

        filter_rules = CacheDict(lambda k: [])
        for rule in data.get('rule', ()):
            files = item_or_list(rule.get('files', []))
            for filter in item_or_list(rule.get('filters', [])):
                filter_rules[filter].extend(files)

        patterns = self.rule_patterns = CacheDict(Pattern)
        filters = self.named_filters = {}
        for name, obj in data.get('filters', {}).items():
            filters[name] = self.build_filter_list(obj)

            files = item_or_list(obj.get('files', []))
            files.extend(filter_rules[name])
            for pattern in files:
                if exclude := pattern.startswith('!'):
                    pattern = pattern[1:]

                # If there is no '/' in the rule, then it applies to the filename only
                dirpart, sep, filepart = pattern.rpartition('/')
                if sep:
                    dirpart = dirpart.lstrip('/')
                else:
                    dirpart = '*'

                if exclude:
                    patterns[dirpart, filepart].exclude_rules.append(name)
                else:
                    patterns[dirpart, filepart].include_rules.append(name)

    def setup(self):
        if not self.path.exists():
            self.path.write_text(CONFIG_TEMPLATE, encoding='ascii')
            print(f'Created template configuration in {self.path.absolute()}')

    def build_filter(self, obj):
        type = obj['type']
        cls = self.filter_classes[type.lower()]
        filter = cls(**obj)

        return filter

    def _build_filter_list(self, filter_list, obj):
        if isinstance(obj, dict):
            sub_filters = obj.get('filters')
            if sub_filters:
                self._build_filter_list(filter_list, sub_filters)

            if obj.get('type'):
                filter_list.append(self.build_filter(obj))

        elif isinstance(obj, list):
            for part in obj:
                self._build_filter_list(filter_list, part)

        elif isinstance(obj, str):
            filter_list.append(obj)
        else:
            raise TypeError(f'Invalid value in filter list: {obj!r}')

    def build_filter_list(self, obj):
        filter_list = []
        self._build_filter_list(filter_list, obj)
        return filter_list

    def resolve_references(self, filter_list):
        while True:
            next_filters = []
            have_references = False
            for filt in filter_list:
                if isinstance(filt, str):
                    next_filters.extend(self.named_filters[filt])
                    have_references = True
                else:
                    next_filters.append(filt)

                if len(next_filters) > MAX_FILTER_LIST:
                    raise ValueError(f'Too many filters in list ({len(next_filters)})')

            if not have_references:
                return next_filters
            else:
                filter_list = next_filters

    def build_filters_for_file(self, path):
        # Make sure path starts with exactly one slash
        dirpart, _, filepart = path.rpartition('/')

        include_rules = set()
        exclude_rules = set()
        for pat in self.rule_patterns.values():
            if (fnmatch.fnmatch(dirpart, pat.dir_pattern) and
                fnmatch.fnmatch(filepart, pat.file_pattern)):
                log.debug('%s: matches %s/%s', path, pat.dir_pattern, pat.file_pattern)
                include_rules.update(pat.include_rules)
                exclude_rules.update(pat.exclude_rules)

        include_rules -= exclude_rules
        if not include_rules:
            if GitFilter.debug:
                log.debug('%s: no filters matched', path)
            return []

        exclude_filters = set()
        seen_filters = set()
        rtnlist = []
        for name, filter_list in self.named_filters.items():
            if name in include_rules:
                rtnlist.extend(filter_list)

        return [filter for filter in rtnlist if filter not in exclude_filters]

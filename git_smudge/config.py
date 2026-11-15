# git_smudge.config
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

import fnmatch
import logging

from pathlib import Path

from ktpanda.fileutils import load_json, save_json
from ktpanda.dictutils import CacheDict

from .filter import GitFilter, FilterGenerator, FileContent
from .builtin_filters import SimpleFilter, InsertLineFilter, CommentOutFilter

log = logging.getLogger('config')

MAX_FILTER_LIST = 5000

CONFIG_TEMPLATE = r'''
## Example configuration.
## See https://toml.io/en/v1.0.0 for TOML syntax

[options]
warn-inconsistent-line-endings = true

## List of plugins to load. The plugin can create one or more subclasses of `GitFilter`.
## Each class can be referenced by name, without `Filter` on the end.
# plugins = [
#     "plugin1.py",
#     "plugin2.py",
# ]

## Define a simple filter that applies to all .c files except foo.c
# [filters.filter1]
# type = "simple"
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

def item_or_list(val):
    return val if isinstance(val, list) else [val]

def _build_filter_list(filter_list, obj):
    if isinstance(obj, dict):
        sub_filters = obj.get('filters')
        if sub_filters:
            _build_filter_list(filter_list, sub_filters)

        if obj.get('type'):
            filter_list.append(obj)

    elif isinstance(obj, list):
        for part in obj:
            _build_filter_list(filter_list, part)

    elif isinstance(obj, str):
        filter_list.append(obj)
    else:
        raise TypeError(f'Invalid value in filter list: {obj!r}')

def _resolve_references(named_filters, input_list, output_list):
    for val in input_list:
        if isinstance(val, str):
            sub_list = named_filters[val]
            if sub_list is None:
                raise ValueError(f'Reference loop detected in filters: {val}')

            # Temporarily remove the referenced list to detect loops
            named_filters[val] = None
            _resolve_references(named_filters, sub_list, output_list)
            named_filters[val] = sub_list
        else:
            output_list.append(val)

class Pattern:
    def __init__(self, pat):
        self.dir_pattern, self.file_pattern = pat
        self.include_rules = []
        self.exclude_rules = []

class ConfigDispatchFilter(FilterGenerator):
    def __init__(self, config):
        super().__init__()
        self.cfg = config

    def get_filters(self, path):
        return self.cfg.get_filters_for_path(path)

class FilterConfig:
    def __init__(self, root):
        self.root = root
        self.filter_classes = {}
        self.named_filters = {}
        self.patterns = []

    @classmethod
    def from_toml(cls, tomlobj, worktree, gitdir):
        plugin_content = []
        patterns = CacheDict(lambda k: [[], []])
        filters = {}

        new_root = {
            'plugins': plugin_content,
            'filters': filters,
            'patterns': patterns
        }

        for obj in tomlobj.get('plugins', ()):
            # support both `plugins = [ ... ]` and [[plugins]] path = ...
            if isinstance(obj, str):
                obj = { 'path': obj }
            path = obj['path']

            # If path starts with '~/', make it relative to the user's home directory. If
            # it starts with '.git/' exactly, then it's relative to the common Git directory,
            # even if it's not in the usual place.
            if path.startswith('.git/'):
                script_path = gitdir / path[5:]
            elif path.startswith('~/'):
                script_path = Path.home() / path[2:]
            else:
                script_path = worktree / path

            log.debug('Loading plugin %s', script_path)
            content = FileContent(script_path, script_path.read_bytes())
            plugin_content.append({'path': str(script_path), 'content': content.get_text().split('\n')})

        filter_rules = CacheDict(lambda k: [])
        for rule in tomlobj.get('rule', ()):
            files = item_or_list(rule.get('files', []))
            for filter in item_or_list(rule.get('filters', [])):
                filter_rules[filter].extend(files)

        for name, obj in tomlobj.get('filters', {}).items():
            filter_list = []
            _build_filter_list(filter_list, obj)
            filters[name] = filter_list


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

                key = dirpart + '/' + filepart
                if exclude:
                    patterns[key][1].append(name)
                else:
                    patterns[key][0].append(name)

        for name, obj in filters.items():
            filters[name] = None
            output_list = []
            _resolve_references(filters, obj, output_list)
            filters[name] = output_list

        return cls(new_root)

    @classmethod
    def load_json(cls, jsonpath):
        root = load_json(jsonpath)
        if root is None:
            return cls({})

        return cls(root)

    def save_json(self, jsonpath):
        new_root = {
            'note': [
                "DO NOT EDIT THIS FILE. EDIT git-smudge.toml, THEN RUN",
                "`git smudge apply` TO APPLY CONFIGURATION CHANGES"
            ],
            'plugins': self.root.get('plugins', []),
            'filters': self.root.get('filters', {}),
            'patterns': self.root.get('patterns', {})
        }
        save_json(jsonpath, new_root)

    def load(self):
        for cls in (SimpleFilter, InsertLineFilter, CommentOutFilter):
            self.add_filter_class(cls)

        for obj in self.root.get('plugins', ()):
            try:
                block = compile(
                    '\n'.join(obj['content']), obj['path'],
                    mode='exec', dont_inherit=True)

                namespace = { 'GitFilter': GitFilter }
                exec(block, namespace)

                for value in namespace.values():
                    if (isinstance(value, type)
                        and issubclass(value, GitFilter)
                        and value is not GitFilter):
                        log.debug('Adding filter class %s', value)
                        self.add_filter_class(value)
            except Exception as ex:
                raise ValueError(f'Failed to load plugin {obj["path"]} (see attached exception)') from ex

        self.named_filters = filters = {}
        for name, filter_list in self.root.get('filters', {}).items():
            filters[name] = new_filter_list = []
            for index, obj in enumerate(filter_list):
                filter_type = obj['type']
                cls = self.filter_classes[filter_type.lower()]
                filter = cls(obj, name, index)
                filter.update_config()
                new_filter_list.append(filter)

        patterns = self.patterns = []
        for key, (include, exclude) in self.root.get('patterns', {}).items():
            dirpart, _, filepart = key.rpartition('/')
            patterns.append((dirpart, filepart, include, exclude))

    def add_filter_class(self, cls):
        name = cls.__name__
        if name.endswith('Filter'):
            name = name[:-6]
        #log.debug('Adding filter class %s as %s', cls, name.lower())
        self.filter_classes[name.lower()] = cls

    def get_filters_for_path(self, path):
        dirpart, _, filepart = path.rpartition('/')

        include_filters = set()
        exclude_filters = set()
        for dir_pattern, file_pattern, include, exclude in self.patterns:
            if (fnmatch.fnmatch(dirpart, dir_pattern) and
                fnmatch.fnmatch(filepart, file_pattern)):

                log.debug('%s: matches %s/%s', path, dir_pattern, file_pattern)
                include_filters.update(include)
                exclude_filters.update(exclude)

        include_filters -= exclude_filters
        if not include_filters:
            log.debug('%s: no filters matched', path)
            return []

        rtnlist = []
        for name, filter_list in self.named_filters.items():
            if name in include_filters:
                rtnlist.extend(filter_list)

        log.debug('Filters for %s: %r', path, rtnlist)
        return rtnlist

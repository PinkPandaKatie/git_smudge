git-smudge
==========

A powerful filter driver for Git which can automatically apply local changes to the
working tree of a repository.

## Installing

Run

```
$ pip3 install git-smudge
```

On Windows, install the MSI built using [the Windows installer instructions](installer/README.md).
It installs `git-smudge.exe` alongside Git for Windows' `git.exe`, making the
command available in Git Bash.

If you're using `bash`, run:

```
$ git smudge comp
```

This will set up tab completion for `git smudge`

## Setting up a filter

The first step is to run:

```
$ git smudge init
```

This will do three things:

* It will create `.git/git-smudge.toml`, and pre-populate it with comments explaining how
  to define filters. For more information on the TOML format, see [the TOML site](https://toml.io/en/v1.0.0).

* It will run `git config filter.git-smudge 'python3 -m git_smudge.runfilter'`. This tells
  `git` how to run our filters.

* It will add `* filter=git-smudge` to `.git/info/attributes` which tells `git` to have
  `git-smudge` handle filtering for all files. Only files which match filters in
  `git-smudge.toml` are actually updated, however.

You can run `git smudge edit` to edit the configuration file, or you can just open it in
your normal editor.

Once you have your configuration set up, run:

```
$ git smudge apply
```

This will read `git-smudge.toml` and apply any filters defined there to the files in your
working tree. If you had already defined filters previously, it will reverse those changes
(using a saved copy of the old configuration). If there are any errors, `git smudge apply`
will try to undo any changes and get back to the previous working state.

If you want to undo all changes, as if a blank configuration were applied, run:

```
$ git smudge clean
```

To see what changes have been applied to files, run:

```
$ git smudge diff
```

If you change the configuration and you want to preview what changes will be applied, run:

```
$ git smudge diff --preview
```

## Built-in filters and options

Filters are defined as named entries in `.git/git-smudge.toml`:

```toml
[filters.my_filter]
type = "simple"
search = "old_value"
replace = "new_value"
files = ["*.py", "!generated.py"]
```

`type` selects the filter and is case-insensitive. It may be `simple`,
`insertline`, or `commentout`, or a type defined by a plugin (see the Plugins
section below). The `files` option contains one pattern or a list of patterns. A
pattern containing `/` matches a path relative to the repository root; a pattern
without `/` matches the file name only. Prefix a pattern with `!` to exclude it.
Multiple named filters can be combined in one `filters` list or under `[[rule]]`
blocks.

### Common options

These options are shared across the built-in filters:

* `files` - One pattern or a list of patterns selecting the files to which the
  filter applies.
* `smudge_check_clean` - If `true` (the default), `git smudge` applies a filter
  only when cleaning the result restores the original text.

These options are shared by `insertline` and `commentout`:

* `matchmode` - How to interpret `after`, `before`, or `match`. It defaults to
  `regex`. Available modes are `regex`, `regex-ext`, `exact`, `exact-nocase`,
  `fuzzy`, and `fuzzy-nocase`.
* `comment_style` - Comment syntax used for filter markers or commented text.
  The default, `auto`, chooses it from the file extension. Run
  `git smudge comment-styles` to list available styles and names.
* `marker_text` - Prefix used to mark inserted or commented text. It normally
  should not need changing.

The `regex-ext` match mode enables Python regular expression extended mode,
which ignores unescaped whitespace and recognizes `#` comments. `fuzzy` matching
normalizes runs of whitespace and is case-sensitive; `fuzzy-nocase` also ignores
case. `exact-nocase` is exact matching with case ignored.

### `simple`

Replaces text literally.

```toml
[filters.api_endpoint]
type = "simple"
search = "https://api.example.test"
replace = "https://api.example.com"
files = "*.conf"
```

Options:

* `search` (required) - Text to find.
* `replace` (required) - Text to substitute.

### `insertline`

Inserts text before or after a matching line. Use `insert` for a string or a list
of lines.

```toml
[filters.extra_log]
type = "insertline"
matchmode = 'exact'
before = 'db_execute(cmd)'
insert = ["log.debug('Database command: %s', cmd)"]
files = "db.py"
```

Options:

* `after` or `before` (one required) - Text or regular expression identifying the
  insertion point.
* `insert` (required) - A string or list of strings to insert.
* `block` - Insert a marked block for a multi-line insertion. The default is
  `true` when `insert` contains more than one line and `false` for one line.
* `skip` - Number of matching lines to skip before inserting. Defaults to `0`.
* `count` - Maximum number of matches where text is inserted. Defaults to `1`.
* `extra_indent` - Extra indentation to add at insertion points. This can be a
  string or an integer number of spaces.

### `commentout`

Comments out lines containing a match.

```toml
[filters.comment_debug]
type = "commentout"
match = '^\s*debug\s*='
matchmode = "regex"
count = 1
files = "*.py"
```

Options:

* `match` (required) - Text or regular expression identifying lines to comment
  out.
* `count` - Maximum number of matches to comment out. The default comments out
  all matches.

### Global options

The `[options]` table controls behavior for the whole configuration:

```toml
[options]
warn-inconsistent-line-endings = false
```

* `warn-inconsistent-line-endings` - Emit a warning when a file contains mixed
  line endings. Defaults to `true`.


## Plugins

`git smudge` supports defining custom filters by specifying a path to a Python
script. This script should subclass `GitFilter` (which is pre-defined when executing the
script). A class which is named `XYZFilter` would define a filter named `XYZ` or `xyz`
(filter names are case-insensitive).

The filter class has two methods, `clean` and `smudge`. Both methods take a single
parameter, `content`, which is used to manage the content of the file. This object has an
attribute `path`, which is an instance of `pathlib.Path`, and methods `get_text()`,
`set_text()`, `get_binary()`, and `set_binary()`. Most filters will be working with text,
but the data can be converted to and from binary as needed.

When running `git smudge apply`, the contents of the plugin script is saved to the working
configuration so that the exact code can be run to reverse those changes even if the code
changes.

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
# git_filter_io

Implements the filter protocol for communicating with Git
'''

import os
import traceback
import logging
from io import BytesIO
from pathlib import Path
from typing import Optional, Union

# Local imports
from .filter import FileContent

proc_log = logging.getLogger('git-process')
filt_log = logging.getLogger('filters')

MAX_PACKET_CONTENT_SIZE = 65516

try:
    # Use `getattr` so pylint doesn't complain about the attribute being missing.
    O_BINARY = getattr(os, 'O_BINARY')
    import msvcrt

    def set_binary_mode(fileno:int):
        '''Makes sure `fileno` is opened in binary mode by the C runtime library. Only has an
        effect on Windows.'''
        msvcrt.setmode(fileno, O_BINARY)

except (ImportError, AttributeError):
    def set_binary_mode(fileno:int):
        pass

class GitFilterIO:
    args = None

    def __init__(self, input, output, filter_gen):
        self.input = input
        self.output = output
        self.filter_gen = filter_gen

    ################################################################################
    # Packet reading
    ################################################################################

    def read_packet(self) -> Optional[bytes]:
        '''Read a packet of data from input. Returns the data as `bytes`, or `None` if a
        null packet (length 0000) is received.'''
        length_data = self.input.read(4)
        if not length_data:
            raise EOFError()

        proc_log.debug('length = %r', length_data)

        ln = int(length_data.decode('ascii'), 16)
        if ln == 0:
            pkt = None
        else:
            pkt = self.input.read(ln - 4)

        proc_log.debug('read packet %d %r', ln, pkt)

        return pkt

    def read_packet_text(self) -> Optional[str]:
        '''Read a packet of data from input, decoded as UTF-8. Newlines at the end are stripped.'''
        data = self.read_packet()
        return None if data is None else data.decode('utf8').rstrip('\n')

    def expect_packet(self, expect):
        '''Read a text packet and ensure its value matches `expect`. Raises ValueError if
        it does not match.'''
        pkt = self.read_packet_text()
        if pkt != expect:
            raise ValueError(f'Expected {expect!r}, got {pkt!r}')

    def read_key_val(self) -> dict[str, str]:
        '''Reads a series of key-value pairs from input, terminated by a null packet.'''
        rtn = {}
        while True:
            pkt = self.read_packet_text()
            if pkt is None:
                return rtn
            key, _, val = pkt.partition('=')
            if key in rtn:
                rtn[key] = rtn[key] + '\n' + val
            else:
                rtn[key] = val

    ################################################################################
    # Packet writing
    ################################################################################

    def write_packet(self, val:Union[str, bytes]):
        if isinstance(val, str):
            val = (val + '\n').encode('utf8')
        length_data = f'{len(val) + 4:04X}'.encode('ascii')

        proc_log.debug('write packet %r %r', length_data, val)
        self.output.write(length_data)
        self.output.write(val)

    def flush(self):
        proc_log.debug('flush')

        self.output.write(b'0000')
        self.output.flush()

    def run_process(self):
        ident = self.read_packet_text()
        if ident != 'git-filter-client':
            raise ValueError(f'Invalid ident {ident!r}')

        header = self.read_key_val()
        if header.get('version') != '2':
            raise ValueError(f'Invalid version {header.get("version")}')

        self.write_packet('git-filter-server')
        self.write_packet('version=2')
        self.flush()

        # Read capabilities from Git. We don't actually need to parse it.
        self.read_key_val()

        self.write_packet('capability=clean')
        self.write_packet('capability=smudge')
        self.flush()

        while True:
            header = self.read_key_val()
            cmd = header['command']
            path = header['pathname']

            if not path:
                raise ValueError('Empty path')

            filters = self.filter_gen.get_filters(path)
            if not filters:
                proc_log.debug('No filters for %s, bailing early', path)
                # Read the data and discard it
                while self.read_packet() is not None:
                    pass
                self.write_packet('status=error')
                self.flush()
                continue

            fp = BytesIO()
            while True:
                pkt = self.read_packet()
                if not pkt:
                    break
                fp.write(pkt)

            data = fp.getvalue()
            if cmd in {'clean', 'smudge'}:
                content = FileContent(Path(path), data, cmd == 'clean')

                try:
                    if cmd == 'smudge':
                        content.smudge(filters)
                    else:
                        content.clean(filters)

                except Exception:
                    proc_log.exception('Failed to %s %s', cmd, path)
                    self.write_packet('status=error')
                    self.flush()
                    continue
            else:
                raise ValueError('Invalid command: {command!r}')

            if not content.changed:
                proc_log.debug('Filters for %s did not change content', path)
                self.write_packet('status=error')
                self.flush()
                continue

            self.write_packet('status=success')
            self.flush()

            fp = BytesIO(content.get_binary())
            while True:
                pkt = fp.read(MAX_PACKET_CONTENT_SIZE)
                if not pkt:
                    break
                self.write_packet(pkt)
            self.flush()
            self.flush()

    def filter_one(self, path, clean):
        data = self.input.read()
        content = FileContent(path, data)
        filters = self.filter_gen.get_filters(path)
        try:
            if clean:
                content.clean(filters)
            else:
                content.smudge(filters)
        except Exception:
            self.output.write(data)
            traceback.print_exc()
        else:
            self.output.write(content.get_binary())

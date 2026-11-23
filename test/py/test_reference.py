"""The td_guide reference files: every Python snippet in them compiles.

A block that is deliberately incomplete (a callback body, a lone method) may start with a `# fragment` line,
and is skipped. Keep those few: a snippet an agent copies should run.
"""

import os
import re
import unittest

REFERENCE = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..', 'reference'))
BLOCK = re.compile(r'^```python[ \t]*\n(.*?)^```[ \t]*$', re.M | re.S)
FRAGMENT = '# fragment'


def python_blocks():
    """(file, line the code starts on, code) for every ```python block in reference/*.md."""
    for name in sorted(os.listdir(REFERENCE)):
        if not name.endswith('.md'):
            continue
        with open(os.path.join(REFERENCE, name), encoding='utf-8') as f:
            text = f.read()
        for m in BLOCK.finditer(text):
            yield name, text.count('\n', 0, m.start(1)) + 1, m.group(1)


class TestReferenceSnippets(unittest.TestCase):

    def test_there_are_snippets(self):
        self.assertGreater(len(list(python_blocks())), 50)

    def test_every_python_block_compiles(self):
        failures = []
        for name, line, code in python_blocks():
            if code.lstrip().startswith(FRAGMENT):
                continue
            try:
                compile(code, f'{name}:{line}', 'exec')
            except SyntaxError as e:
                failures.append(f'{name}:{line + (e.lineno or 1) - 1}: {e.msg}')
        self.assertEqual(failures, [], 'Python blocks that don\'t compile:\n' + '\n'.join(failures))

    def test_fragments_stay_few(self):
        fragments = [f'{n}:{l}' for n, l, code in python_blocks() if code.lstrip().startswith(FRAGMENT)]
        self.assertLessEqual(len(fragments), 5, f'too many {FRAGMENT} blocks: {fragments}')


if __name__ == '__main__':
    unittest.main()

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from artifact_code_compat import code_matches, LAYOUT_TRANSITIONS

class CompatibilityTests(unittest.TestCase):
    def test_reviewed_transition_lf_crlf_and_unknown_edits(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'source.py'
            for name,pins in LAYOUT_TRANSITIONS.items():
                data=(root/name).read_bytes().replace(b'\r\n',b'\n')
                for variant in (data,data.replace(b'\n',b'\r\n')):
                    target.write_bytes(variant)
                    for before in pins['before']:
                        self.assertTrue(code_matches(name,target,before))
                    self.assertFalse(code_matches(name,target,'0'*64))
                    self.assertFalse(code_matches('unknown.py',target,pins['before'][0]))
                target.write_bytes(data+b'\n# unreviewed change\n')
                for before in pins['before']:
                    self.assertFalse(code_matches(name,target,before))
    def test_exact_hash_still_supported_without_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'exact.py';path.write_bytes(b'original')
            self.assertTrue(code_matches('exact.py',path,hashlib.sha256(b'original').hexdigest()))
            self.assertFalse(code_matches('exact.py',path,'0'*64))

if __name__=='__main__':unittest.main()

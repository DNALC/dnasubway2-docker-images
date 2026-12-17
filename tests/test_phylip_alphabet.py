"""Validation tests for PHYLIP DNA FASTA input handling."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_wrapper(relative_path: str, module_name: str):
    spec = spec_from_file_location(module_name, ROOT / relative_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load wrapper: {relative_path}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WRAPPERS = (
    load_wrapper("phylip-ml-container/run_phylip_ml.py", "phylip_ml_wrapper"),
    load_wrapper("phylip-nj-container/run_phylip_nj.py", "phylip_nj_wrapper"),
)


class PhylipDnaAlphabetTests(unittest.TestCase):
    def parse_text(self, wrapper, text: str):
        with tempfile.TemporaryDirectory() as temporary:
            fasta = Path(temporary) / "alignment.fasta"
            fasta.write_text(text, encoding="ascii")
            return wrapper.parse_fasta(fasta)

    def test_period_is_rejected_by_both_wrappers(self):
        alignment = ">one\nACGT\n>two\nACGT\n>three\nACG.\n"
        for wrapper in WRAPPERS:
            with self.subTest(wrapper=wrapper.__name__):
                with self.assertRaisesRegex(ValueError, "unsupported"):
                    self.parse_text(wrapper, alignment)

    def test_empty_alignment_is_rejected(self):
        alignment = ">one\n\n>two\n\n>three\n\n"
        for wrapper in WRAPPERS:
            with self.subTest(wrapper=wrapper.__name__):
                with self.assertRaisesRegex(ValueError, "Empty|no nucleotide"):
                    self.parse_text(wrapper, alignment)

    def test_iupac_and_gap_symbols_are_accepted(self):
        alignment = (
            ">one\nACGTUNRYSWKMBDHVX?-O\n"
            ">two\nACGTUNRYSWKMBDHVX?-O\n"
            ">three\nACGTUNRYSWKMBDHVX?-O\n"
        )
        for wrapper in WRAPPERS:
            with self.subTest(wrapper=wrapper.__name__):
                records = self.parse_text(wrapper, alignment)
                self.assertEqual(len(records), 3)

    def test_unmatched_outgroup_is_rejected_instead_of_defaulting_to_first(self):
        alignment = ">outgroup\nACGT\n>second\nACGA\n>third\nACGG\n"
        for wrapper in WRAPPERS:
            with self.subTest(wrapper=wrapper.__name__):
                records = self.parse_text(wrapper, alignment)
                if wrapper is WRAPPERS[0]:
                    with self.assertRaisesRegex(ValueError, "does not match"):
                        wrapper.resolve_outgroup("not-a-taxon", records)
                else:
                    with tempfile.TemporaryDirectory() as temporary:
                        labels = wrapper.write_phylip_interleaved(
                            records, Path(temporary) / "infile"
                        )
                        with self.assertRaisesRegex(ValueError, "does not match"):
                            wrapper.resolve_outgroup("not-a-taxon", records, labels)


if __name__ == "__main__":
    unittest.main()

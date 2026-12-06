import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from matplotlib.backends.backend_pdf import PdfPages

from enron_net import leakscan
from enron_net.__main__ import main
from helpers import ROOT, at, run


@pytest.fixture(autouse=True)
def empty_allowlist(tmp_path, monkeypatch):
    path = tmp_path / "empty_allowlist.txt"
    path.write_text("")
    monkeypatch.setenv("LEAK_ALLOWLIST", str(path))


@pytest.fixture
def private(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    lookup = pa.table(
        {
            "address_norm": [at("jane.q.doe", "enron.com"), "/o=enron/ou=na/cn=recipients/cn=jdoe"],
            "display_name": ["Doe, Janet", "Walter Mockberg"],
        }
    )
    pq.write_table(lookup, folder / "lookup.parquet")
    pq.write_table(pa.table({"mailbox_path": ["maildir/doe-j"]}), folder / "mailboxes.parquet")
    return folder


def scan(path, private_dir=None):
    findings, _ = leakscan.scan_paths([path], private_dir)
    return findings


def reasons(findings):
    return {f.reason for f in findings}


def text_file(tmp_path, content, name="a.txt"):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_clean_text_passes(tmp_path):
    assert scan(text_file(tmp_path, "monthly emails rose by 12 percent\n"), tmp_path / "none") == []


def test_check1_email_address(tmp_path):
    found = scan(text_file(tmp_path, "contact " + at("x.y", "mail.test")), tmp_path / "none")
    assert reasons(found) == {"email address"}


def test_package_version_pins_are_not_addresses(tmp_path):
    path = text_file(tmp_path, "npx @marp-team/marp-cli@4.0.3 and pkg@1.2.3")
    assert scan(path, tmp_path / "none") == []


@pytest.mark.parametrize(
    "text",
    [
        "/O=ENRON/OU=NA/CN=RECIPIENTS/CN=ABC",
        "IMCEANOTES-Some+20Name+40ENRON",
        "cn=recipients",
    ],
)
def test_check1_exchange_lotus_without_at(tmp_path, text):
    found = scan(text_file(tmp_path, text), tmp_path / "none")
    assert reasons(found) == {"Exchange/Lotus address form"}


@pytest.mark.parametrize("word", ["BODY-SENTINEL", "SUBJECT-SENTINEL"])
def test_check2_marker_words(tmp_path, word):
    found = scan(text_file(tmp_path, f"x {word} y"), tmp_path / "none")
    assert reasons(found) == {"marker word"}


def test_check3_private_address(tmp_path, private):
    found = scan(text_file(tmp_path, at("jane.q.doe", "enron.com")), private)
    assert reasons(found) == {"address from private lookup"}


@pytest.mark.parametrize(
    "text", ["Janet Doe", "Doe, Janet", "Janet Q. Doe", "janet doe wrote", "WALTER MOCKBERG"]
)
def test_check3_private_name_and_variants(tmp_path, private, text):
    found = scan(text_file(tmp_path, f"see {text} here"), private)
    assert reasons(found) == {"name from private lookup"}


def test_check3_partial_names_pass(tmp_path, private):
    assert scan(text_file(tmp_path, "Janet and Doe and Walter"), private) == []


def test_check3_mailbox_folder_name(tmp_path, private):
    found = scan(text_file(tmp_path, "folder doe-j was big"), private)
    assert reasons(found) == {"mailbox folder name from private lookup"}


def test_check3_private_name_inside_parquet_cell(tmp_path, private):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"category": ["internal", "Janet Doe"]}), path)
    assert reasons(scan(path, private)) == {"name from private lookup"}


def test_check4_column_not_on_allow_list(tmp_path):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"email_id": [1], "display_name": ["x"]}), path)
    found = scan(path, tmp_path / "none")
    assert reasons(found) == {"column not on allow list"}
    assert [f.sample for f in found] == ["display_name"]


def test_check4_allowed_columns_pass(tmp_path):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"email_id": [1], "category": ["internal"]}), path)
    assert scan(path, tmp_path / "none") == []


def test_check4_column_from_other_file_is_not_allowed(tmp_path):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"kind": ["to"]}), path)
    assert reasons(scan(path, tmp_path / "none")) == {"column not on allow list"}


def test_parquet_cells_are_scanned(tmp_path):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"category": [at("a", "mail.test")]}), path)
    assert reasons(scan(path, tmp_path / "none")) == {"email address"}


def test_pdf_text_is_scanned(tmp_path):
    path = tmp_path / "slides.pdf"
    with PdfPages(path) as pdf:
        fig = plt.figure()
        fig.text(0.1, 0.5, "write to " + at("leaky", "mail.test"))
        pdf.savefig(fig)
        plt.close(fig)
    assert reasons(scan(path, tmp_path / "none")) == {"email address"}


def test_output_masks_to_three_characters(tmp_path, capsys):
    path = text_file(tmp_path, at("secretperson", "mail.test"))
    finding = scan(path, tmp_path / "none")[0]
    shown = str(finding)
    assert shown.endswith("sec***")
    assert "secretperson" not in shown
    assert leakscan.mask("ab") == "ab***"


def test_allowlist_exempts_exact_strings(tmp_path, monkeypatch):
    allowed = at("hello", "physaric.com")
    allow = text_file(tmp_path, f"{allowed} # brief contact\n", "allow.txt")
    monkeypatch.setenv("LEAK_ALLOWLIST", str(allow))
    ok = text_file(tmp_path, allowed, "ok.txt")
    bad = text_file(tmp_path, at("other", "physaric.com"), "bad.txt")
    assert scan(ok, tmp_path / "none") == []
    assert reasons(scan(bad, tmp_path / "none")) == {"email address"}


def test_repo_allowlist_has_brief_contact():
    assert at("hello", "physaric.com") in leakscan.load_allowlist(ROOT / "leak_allowlist.txt")


def test_reduced_scan_is_announced(tmp_path, capsys):
    path = text_file(tmp_path, "fine")
    assert main(["leakscan", str(path)]) == 0
    assert "reduced scan" in capsys.readouterr().err


def test_full_scan_not_called_reduced(tmp_path, private, capsys, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(private.parent))
    path = text_file(tmp_path, "fine")
    assert main(["leakscan", str(path)]) == 0
    assert "reduced" not in capsys.readouterr().err


def test_cli_exit_code_and_output(tmp_path, capsys):
    path = text_file(tmp_path, at("secretperson", "mail.test"))
    assert main(["leakscan", str(path)]) == 1
    captured = capsys.readouterr()
    assert "sec***" in captured.out
    assert "secretperson" not in captured.out + captured.err


def test_missing_default_paths_are_skipped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert leakscan.run() == 0


def test_binary_files_are_not_findings(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(b"\x89PNG\0\0" + at("a", "b.test").encode())
    assert scan(path, tmp_path / "none") == []


def test_scales_to_20k_names(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    names = [f"First{i} Last{i}" for i in range(20_000)]
    addrs = [at(f"u{i}", "enron.com") for i in range(20_000)]
    pq.write_table(
        pa.table({"address_norm": addrs, "display_name": names}), folder / "lookup.parquet"
    )
    lookup = leakscan.load_lookup(folder)
    lines = [f"row {i} first{i % 20_000} something last{i}" for i in range(50_000)]
    lines.append("Last77, First77")
    start = time.time()
    found = leakscan.scan_text("\n".join(lines), lookup)
    assert time.time() - start < 20
    assert ("name from private lookup", "last77 first77") in found


@pytest.mark.parametrize(
    "array",
    [
        pa.array([[at("x", "mail.test")]], pa.list_(pa.string())),
        pa.array([[at("x", "mail.test")]], pa.large_list(pa.string())),
        pa.array([{"a": at("x", "mail.test")}], pa.struct([("a", pa.string())])),
        pa.array([{"a": [at("x", "mail.test")]}], pa.struct([("a", pa.list_(pa.string()))])),
    ],
)
def test_nested_columns_are_scanned(tmp_path, array):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"category": array}), path)
    assert "email address" in reasons(scan(path, tmp_path / "none"))


def test_binary_parquet_column_is_flagged(tmp_path):
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"category": pa.array([b"abc"], pa.binary())}), path)
    assert reasons(scan(path, tmp_path / "none")) == {"binary or map column"}


@pytest.mark.parametrize("text", ["Jeff.Doe/HOU/ECT@ECT", "jeff doe/HOU/ECT@enron", "x@ect"])
def test_lotus_form_without_dot(tmp_path, text):
    found = scan(text_file(tmp_path, text), tmp_path / "none")
    assert reasons(found) == {"Exchange/Lotus address form"}


def test_plain_enron_address_is_not_reported_as_lotus(tmp_path):
    found = scan(text_file(tmp_path, at("a", "enron.com")), tmp_path / "none")
    assert reasons(found) == {"email address"}


def test_utf16_file_is_decoded(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(("x " + at("leaky", "mail.test")).encode("utf-16"))
    assert reasons(scan(path, tmp_path / "none")) == {"email address"}


def test_binary_file_prints_notice(tmp_path, capsys):
    path = tmp_path / "a.png"
    path.write_bytes(b"\x89PNG\0\0")
    assert scan(path, tmp_path / "none") == []
    assert "skipped binary file" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["see doe-j.", "folder (doe-j).", "doe-j-", "'doe-j',", "_doe-j_"])
def test_folder_name_with_trailing_punctuation(tmp_path, private, text):
    found = scan(text_file(tmp_path, text), private)
    assert reasons(found) == {"mailbox folder name from private lookup"}


@pytest.fixture
def allow_file(tmp_path, monkeypatch):
    def make(*entries):
        path = tmp_path / "allow.txt"
        path.write_text("".join(f"{e} # test\n" for e in entries))
        monkeypatch.setenv("LEAK_ALLOWLIST", str(path))

    return make


def test_allowlist_applies_to_marker_words_under_src(tmp_path, allow_file, monkeypatch):
    allow_file("BODY-SENTINEL")
    monkeypatch.chdir(tmp_path)
    path = text_file(tmp_path, "BODY-SENTINEL and SUBJECT-SENTINEL", "src/a.md")
    found = scan(path, tmp_path / "none")
    assert [f.sample for f in found] == ["SUBJECT-SENTINEL"]


@pytest.mark.parametrize("folder", ["deliverables", "docs", "data/work", "elsewhere"])
def test_marker_allowlist_never_applies_outside_src_tests(
    tmp_path, allow_file, monkeypatch, folder
):
    allow_file("BODY-SENTINEL")
    monkeypatch.chdir(tmp_path)
    path = text_file(tmp_path, "BODY-SENTINEL", f"{folder}/x.md")
    assert reasons(scan(path, tmp_path / "none")) == {"marker word"}


@pytest.mark.parametrize("folder", ["deliverables", "data/work"])
def test_marker_in_public_folders_fails_with_the_repo_allowlist(tmp_path, monkeypatch, folder):
    monkeypatch.setenv("LEAK_ALLOWLIST", str(ROOT / "leak_allowlist.txt"))
    monkeypatch.chdir(tmp_path)
    path = text_file(tmp_path, "BODY-SENTINEL SUBJECT-SENTINEL", f"{folder}/x.md")
    found = scan(path, tmp_path / "none")
    assert {f.sample for f in found} == {"BODY-SENTINEL", "SUBJECT-SENTINEL"}


def test_scoped_entry_only_applies_under_its_prefixes(tmp_path, allow_file, monkeypatch):
    path = tmp_path / "allow.txt"
    path.write_text("/O=ENRON/… | docs/ # scoped\n")
    monkeypatch.setenv("LEAK_ALLOWLIST", str(path))
    monkeypatch.chdir(tmp_path)
    inside = text_file(tmp_path, "/O=ENRON/…", "docs/a.md")
    outside = text_file(tmp_path, "/O=ENRON/…", "notes/a.md")
    assert scan(inside, tmp_path / "none") == []
    assert reasons(scan(outside, tmp_path / "none")) == {"Exchange/Lotus address form"}


def test_unclear_names_are_scanned(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    pq.write_table(
        pa.table({"address_norm": ["x"], "display_name": ["y"]}), folder / "lookup.parquet"
    )
    pq.write_table(pa.table({"name_key": ["pat doublename"]}), folder / "unclear.parquet")
    found = scan(text_file(tmp_path, "met Pat Doublename today"), folder)
    assert reasons(found) == {"name from private lookup"}


def test_allowlist_applies_to_exchange_forms_by_exact_token(tmp_path, allow_file):
    allow_file("/O=ENRON/…")
    path = text_file(tmp_path, "forms like `/O=ENRON/…` are common")
    assert scan(path, tmp_path / "none") == []
    real = text_file(tmp_path, "/O=ENRON/OU=NA/CN=RECIPIENTS/CN=ABC", "b.txt")
    assert reasons(scan(real, tmp_path / "none")) == {"Exchange/Lotus address form"}


def test_allowlist_applies_to_names_and_columns(tmp_path, private, allow_file):
    allow_file("janet doe", "display_name")
    assert scan(text_file(tmp_path, "see Janet Doe"), private) == []
    path = tmp_path / "emails.parquet"
    pq.write_table(pa.table({"email_id": [1], "display_name": ["x"]}), path)
    assert scan(path, private) == []


def test_repo_allowlist_lets_the_public_files_pass():
    tracked = run(["git", "ls-files", "deliverables", "README.md"]).stdout.split()
    public = [p for p in tracked if p.endswith(".md")]
    assert public
    allow = leakscan.load_allowlist(ROOT / "leak_allowlist.txt")
    found = [f for p in public for f in leakscan.scan_file(ROOT / p, None, allow)]
    assert found == []

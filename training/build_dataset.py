"""Generate diverse, entity-disjoint BIO-tagged corpora for pretraining and domain fine-tuning."""

import json
from pathlib import Path
import random
import sys
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.finetuned_slm import tokenize_with_spans  # noqa: E402


ENTITY_POOLS: Dict[str, Dict[str, List[str]]] = {
    "pretrain": {
        "PERSON": [
            "John Carter", "Sarah Jenkins", "Michael Torres", "Olivia Brooks",
            "Liam Patel", "Emma Rivera", "Noah Kim", "Ava Foster",
            "Daniel Cho", "Hannah Walsh", "Carlos Gomez", "Rachel Adams",
        ],
        "EMAIL": [
            "j.carter@mail.org", "sarah.j@work.net", "mtorres@demo.io",
            "olivia@corp.org", "liam.patel@site.com", "emma.r@example.net",
            "dcho@inbox.org", "hwalsh@company.co",
        ],
        "PHONE": [
            "415-555-0111", "(212) 555-0144", "312-555-0177",
            "617-555-0122", "206-555-0188", "(305) 555-0190",
        ],
        "SSN": ["111-22-3333", "222-33-4444", "333-44-5555", "444-55-6666"],
        "ADDRESS": [
            "120 Oak Avenue", "450 Pine Street", "88 Cedar Road",
            "305 Maple Boulevard", "712 Willow Lane",
        ],
        "MONEY": ["$12,500.00", "$4,200.00", "$95,000.00", "$1,850.00", "$320.00"],
        "SECRET": [
            "sk_live_pretrain9911a", "AIzaSyPretrainKey7712", "ghp_PretrainTok99812x",
            "AKIAIOSFODNN7PRETRN1", "xoxb-1122334455-pretrain",
        ],
        "CREDIT_CARD": ["4111-2222-3333-4444", "5500-1111-2222-3333"],
    },
    "train": {
        "PERSON": [
            "Alice Mercer", "David Thorne", "Priya Nair", "Robert Hayes",
            "Chloe Bennett", "Samuel Ortiz", "Grace Coleman", "Henry Wu",
            "Laura Diaz", "Ethan Ross", "Megan Kowalski", "Brian OConnor",
            "Tessa Gallagher", "Victor Alvarez",
        ],
        "EMAIL": [
            "alice.mercer@lawfirm.org", "d.thorne@counsel.net", "priya.nair@legal.io",
            "rhayes@court.org", "c.bennett@firm.com", "sortiz@chambers.org",
            "mkowalski@litigation.io", "boconnor@briefs.net",
        ],
        "PHONE": [
            "415-555-0130", "(646) 555-0195", "305-555-0142",
            "512-555-0161", "404-555-0174", "(713) 555-0118",
        ],
        "SSN": ["512-34-6789", "623-45-7890", "734-56-8901", "845-67-9012", "956-78-0123"],
        "ADDRESS": [
            "210 Market Street", "900 Congress Avenue", "44 Beacon Lane",
            "1750 Peachtree Road", "620 Chestnut Drive", "815 Elm Court",
        ],
        "MONEY": ["$45,000.00", "$150,000.00", "$27,500.00", "$310,000.00", "$8,950.00"],
        "SECRET": [
            "sk_live_train8812abc9", "AIzaSyTrainKey0045xyz", "ghp_TrainToken112233",
            "AKIAIOSFODNN7TRAIN99", "xoxb-9988776655-trainkey",
        ],
        "CREDIT_CARD": ["4532-1100-2200-3300", "5412-7500-8800-9900", "6011-2233-4455-6677"],
    },
    "val": {
        "PERSON": [
            "Rebecca Shaw", "Kevin Alvarez", "Natalie Brooks", "Owen Gallagher",
            "Claire Donovan", "Derek Hoffman",
        ],
        "EMAIL": [
            "r.shaw@valcase.org", "kalvarez@valfirm.io", "nbrooks@val.net",
            "cdonovan@appeal.org",
        ],
        "PHONE": ["213-555-0155", "(718) 555-0181", "858-555-0133", "602-555-0167"],
        "SSN": ["901-23-4567", "812-34-5670", "723-45-6781"],
        "ADDRESS": ["550 Broadway Avenue", "19 Walnut Drive", "401 Birch Street"],
        "MONEY": ["$62,000.00", "$180,000.00", "$9,400.00"],
        "SECRET": [
            "sk_live_val7722mnop1", "AIzaSyValKey9911qrst",
            "ghp_ValSecret445566", "xoxb-5544332211-valtok",
        ],
        "CREDIT_CARD": ["4916-3300-4400-5500"],
    },
    "test": {
        "PERSON": [
            "Elena Vance", "Marcus Sterling", "Nora Patel", "Arthur Pendelton",
            "Sophia Lin", "Lucas Grant", "Maya Lin", "Trevor Davis",
            "Julian Mercer", "Rachel Green", "Owen Wright", "Clara Oswald",
        ],
        "EMAIL": [
            "elena.vance@example.org", "nora.patel@lawmail.org", "sophia.lin@venture.io",
            "lucas.grant@records.org", "trevor.davis@example.com", "clara@oswald-legal.net",
        ],
        "PHONE": ["(415) 555-0148", "312-555-0199", "(212) 555-0173", "617-555-0188", "408-555-0129"],
        "SSN": ["123-45-6789", "987-65-4321", "456-78-9012", "555-12-3456", "999-88-7766"],
        "ADDRESS": ["742 Evergreen Street", "100 Market Street", "880 Harbor Boulevard", "310 Summit Avenue"],
        "MONEY": ["$85,000.00", "$250,000.00", "$15,000.00", "$42,500.00"],
        "SECRET": [
            "sk_live_test6611wxyz2", "AIzaSyTestHeldOut882",
            "ghp_HeldOutTok778899", "xoxb-7766554433-heldout",
        ],
        "CREDIT_CARD": ["4024-0071-1234-5678", "3782-8224-6310-0051"],
    },
}

PRETRAIN_TEMPLATES = [
    "Contact {PERSON} via email {EMAIL} or phone {PHONE} regarding invoice {MONEY}.",
    "User {PERSON} updated billing address to {ADDRESS} with card {CREDIT_CARD}.",
    "System alert: credential {SECRET} detected for account {EMAIL} (SSN {SSN}).",
    "Profile record: Name: {PERSON}, Phone: {PHONE}, Address: {ADDRESS}.",
    "Notice: {PERSON} authorized transfer of {MONEY} and confirmed {EMAIL}.",
    "Audit entry: key {SECRET} rotated by {PERSON} on {PHONE}.",
    "Please forward the signed attachment to {PERSON} at {EMAIL} before Friday.",
    "Confirmed delivery to {ADDRESS}; billed {MONEY} to card {CREDIT_CARD}.",
]

FINETUNE_TEMPLATES = [
    # Legal / courtroom styles (both prefixed and un-prefixed mentions)
    "MOTION FOR SUMMARY JUDGMENT: Plaintiff {PERSON} ({EMAIL}, SSN {SSN}) seeks {MONEY} in damages in Supreme Court.",
    "DEPOSITION TRANSCRIPT: Witness {PERSON} confirmed phone {PHONE} and residence {ADDRESS} under sworn testimony.",
    "CONFIDENTIALITY AGREEMENT: Signatory {PERSON} at {ADDRESS} agrees to indemnify up to {MONEY} under Delaware Law.",
    "OPINION OF THE COURT: Appellant {PERSON} (SSN {SSN}) appealed {MONEY} sanctions; judgment affirmed.",
    "NOTICE OF SUBPOENA: Records Custodian {PERSON} ({EMAIL}, {PHONE}) must certify Exhibit A and chain of custody.",
    "Docket 26-CV-1041: Counsel {PERSON} submitted billing statement for {MONEY} using card {CREDIT_CARD}.",
    "Please send the unredacted discovery packet to {PERSON} ({EMAIL}) or call {PHONE} regarding Case No. 26-CV-2088.",
    "During cross-examination, {PERSON} testified that {MONEY} was wired from {ADDRESS} on 2026-04-12.",
    "Attached is the motion drafted by {PERSON}; reach {EMAIL} for verification under Federal Rule 26.",
    # Computer workspace / shell / logs / config styles
    "shell_stdout: user={PERSON} home=/workspace/cases email={EMAIL} api_key={SECRET} status=active",
    "config_json: {{\"owner\": \"{PERSON}\", \"contact\": \"{EMAIL}\", \"token\": \"{SECRET}\", \"limit\": \"{MONEY}\"}}",
    "grep_hit: /var/log/auth.log: failed auth for {PERSON} ({PHONE}) key={SECRET} ssn={SSN}",
    "env_scan: SERVICE_TOKEN={SECRET} ADMIN_EMAIL={EMAIL} BILLING_CARD={CREDIT_CARD}",
    "cat notes.md: Meeting with {PERSON} at {ADDRESS} about {MONEY} settlement and {SECRET} rotation.",
    "2026-12-09T14:22:01Z WARN auth_failure actor={PERSON} phone={PHONE} secret={SECRET}",
]

NEGATIVE_TEMPLATES = [
    "In Supreme Court precedent, Summary Judgment requires no genuine dispute of material fact.",
    "The Southern District of New York reviewed Federal Rule 26 and ordered standard discovery schedules.",
    "Confidential Information under Delaware Court of Chancery rules excludes public appellate opinions.",
    "Under the Fourth Amendment and Administrative Procedure Act, administrative subpoenas require particularity.",
    "shell_stdout: total 48 drwxr-xr-x 2 app app 4096 Dec 09 workspace/filings",
    "git_status: On branch main nothing to commit working tree clean",
    "Case No. 26-CV-0042 Motion to Dismiss Confidentiality Agreement Exhibit A",
    "15 legal_samples.jsonl motion_summary.md deposition_transcript.txt contract_nda.json",
    "Docket 25-APP-512 Opinion of the Court affirmed in part and remanded on 2026-02-01.",
]


def _render_and_tag(template: str, pool: Dict[str, List[str]], rng: random.Random) -> Dict[str, Any]:
    spans: List[Tuple[int, int, str]] = []
    out_parts: List[str] = []
    idx = 0
    cursor = 0
    while idx < len(template):
        if template[idx] == "{":
            close_idx = template.find("}", idx)
            if close_idx != -1:
                placeholder = template[idx + 1 : close_idx]
                if placeholder == "{":
                    out_parts.append("{")
                    cursor += 1
                    idx += 2
                    continue
                if placeholder in pool:
                    val = rng.choice(pool[placeholder])
                    start = cursor
                    out_parts.append(val)
                    cursor += len(val)
                    spans.append((start, cursor, placeholder))
                    idx = close_idx + 1
                    continue
        if template[idx : idx + 2] == "}}":
            out_parts.append("}")
            cursor += 1
            idx += 2
            continue
        out_parts.append(template[idx])
        cursor += 1
        idx += 1

    text = "".join(out_parts)
    toks_with_spans = tokenize_with_spans(text)
    tokens: List[str] = []
    tags: List[str] = []

    for tok, t_start, t_end in toks_with_spans:
        tokens.append(tok)
        assigned = "O"
        for e_start, e_end, ent_type in spans:
            if t_start >= e_start and t_end <= e_end:
                prefix = "B" if t_start == e_start else "I"
                assigned = f"{prefix}-{ent_type}"
                break
        tags.append(assigned)

    return {
        "text": text,
        "tokens": tokens,
        "tags": tags,
        "entities": [
            {"text": text[s:e], "type": etype, "start": s, "end": e} for s, e, etype in spans
        ],
    }


def build_all_splits(out_dir: Path, seed: int = 42) -> Dict[str, int]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    counts = {
        "pretrain": 320,
        "train": 520,
        "val": 140,
        "test": 180,
    }
    written: Dict[str, int] = {}

    for split_name, total in counts.items():
        pool = ENTITY_POOLS[split_name]
        templates = PRETRAIN_TEMPLATES if split_name == "pretrain" else FINETUNE_TEMPLATES
        records: List[Dict[str, Any]] = []

        neg_count = max(12, total // 8)
        pos_count = total - neg_count

        for _ in range(pos_count):
            tmpl = rng.choice(templates)
            records.append(_render_and_tag(tmpl, pool, rng))
        for _ in range(neg_count):
            tmpl = rng.choice(NEGATIVE_TEMPLATES)
            records.append(_render_and_tag(tmpl, pool, rng))

        rng.shuffle(records)
        split_path = out_dir / f"pii_ner_{split_name}.jsonl"
        split_path.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8",
        )
        written[split_name] = len(records)

    return written


if __name__ == "__main__":
    data_dir = REPO_ROOT / "training" / "data"
    summary = build_all_splits(data_dir)
    print(json.dumps({"data_dir": str(data_dir), "splits": summary}, indent=2))

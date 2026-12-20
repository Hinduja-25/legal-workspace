import argparse
import json
from hashlib import sha256
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import Document, Firm, Matter, SourceRevision
from app.revisions import create_main_branch


MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def import_sources(
    manifest_path: Path, cipher: Fernet, include_replacements: bool
) -> tuple[int, int]:
    manifest_path = manifest_path.resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    seed = json.loads(
        manifest_path.with_name("seed_data.json").read_text(encoding="utf-8")
    )
    firm_names = {row["id"]: row["name"] for row in seed["firms"]}
    source_root = (manifest_path.parent / "sources").resolve()
    entries = sorted(
        manifest["logical_source_revisions"], key=lambda row: row["source_revision"]
    )
    inserted = 0
    skipped = 0

    with SessionLocal.begin() as session:
        for row in entries:
            previous = row["replaces_source_revision"]
            if previous is not None and not include_replacements:
                continue

            file_entry, = row["files"]
            path = (manifest_path.parent / file_entry["path"]).resolve()
            if not path.is_relative_to(source_root):
                raise ValueError(f"Source file must be under sources/: {path.name}")

            media_type = MEDIA_TYPES.get(path.suffix.lower())
            if media_type is None:
                raise ValueError(f"Unsupported source format: {path.name}")

            original = path.read_bytes()
            digest = sha256(original).hexdigest()
            if digest != file_entry["sha256"]:
                raise ValueError(f"SHA-256 mismatch: {path.name}")

            matter = session.scalars(
                select(Matter)
                .join(Firm, Firm.id == Matter.firm_id)
                .where(
                    Matter.code == row["matter_id"],
                    Firm.name == firm_names[row["firm_id"]],
                )
            ).one()

            document = session.scalar(
                select(Document).where(
                    Document.matter_id == matter.id,
                    Document.source_key == row["source_id"],
                )
            )
            if document is None:
                document = Document(
                    matter_id=matter.id,
                    source_key=row["source_id"],
                    title=path.name,
                )
                session.add(document)
                session.flush()

            existing = session.scalar(
                select(SourceRevision).where(
                    SourceRevision.document_id == document.id,
                    SourceRevision.version == row["source_revision"],
                )
            )
            if existing is not None:
                if existing.sha256 != digest or existing.replaces_version != previous:
                    raise ValueError(f"Existing source revision differs: {path.name}")
                skipped += 1
                continue

            session.add(
                SourceRevision(
                    document_id=document.id,
                    version=row["source_revision"],
                    replaces_version=previous,
                    original_filename=path.name,
                    media_type=media_type,
                    sha256=digest,
                    byte_size=len(original),
                    ciphertext=cipher.encrypt(original),
                )
            )
            inserted += 1

        # Every imported Word document gets an editable `main` draft (revision r1).
        session.flush()
        for document in session.scalars(select(Document).order_by(Document.id)):
            try:
                with session.begin_nested():
                    create_main_branch(session, document, author_id=None)
            except ValueError as exc:
                print(f"{document.title}: preview only ({exc})")

    return inserted, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description="Import original document fixtures.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--include-replacements", action="store_true")
    args = parser.parse_args()

    cipher = Fernet(settings.document_encryption_key.get_secret_value().encode("ascii"))
    inserted, skipped = import_sources(args.manifest, cipher, args.include_replacements)
    print(f"Imported {inserted} source revisions. Skipped {skipped} already imported.")


if __name__ == "__main__":
    main()
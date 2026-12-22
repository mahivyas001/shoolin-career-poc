"""Live OneDrive API verification & benchmark script (cleans up all test files)."""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import time
import uuid
import zipfile

import httpx

BASE_URL = "http://127.0.0.1:8000"
CAND_HEADERS = {"X-User-Id": "poc-verify-cand", "X-User-Role": "candidate"}
ADMIN_HEADERS = {"X-User-Id": "poc-verify-admin", "X-User-Role": "admin"}


def _make_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document></w:document>")
    return buf.getvalue()


def _make_plain_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "not a docx")
    return buf.getvalue()


def _cleanup(client: httpx.Client, file_ids: list[str]) -> None:
    for fid in file_ids:
        r = client.delete(f"{BASE_URL}/files/{fid}/permanent", headers=ADMIN_HEADERS, timeout=30.0)
        assert r.status_code == 200, f"Cleanup failed for {fid}: {r.status_code} {r.text}"


def run_live_api_verification() -> None:
    print("=== Live End-to-End API Verification ===")
    created_file_ids: list[str] = []
    with httpx.Client(timeout=60.0) as client:
        # 1. Unauthenticated -> 401
        r_unauth = client.get(f"{BASE_URL}/files")
        print(f"unauthenticated_get_files: {r_unauth.status_code}")
        assert r_unauth.status_code == 401

        # 2. POST /candidates with .pdf, .doc, .docx
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
        doc_bytes = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 64
        docx_bytes = _make_docx()

        for ext, payload, mime in [
            ("pdf", pdf_bytes, "application/pdf"),
            ("doc", doc_bytes, "application/msword"),
            ("docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ]:
            r = client.post(
                f"{BASE_URL}/candidates",
                headers=CAND_HEADERS,
                data={
                    "name": f"poc-verify-{ext}",
                    "email": f"poc-verify-{ext}@example.com",
                    "contact_number": "9999999999",
                },
                files={"resume": (f"poc-verify.{ext}", payload, mime)},
            )
            print(f"post_candidate_{ext}: {r.status_code}")
            assert r.status_code == 201, r.text
            created_file_ids.append(r.json()["file"]["id"])

        # 3. Spoofed / oversized rejections
        r_fake_docx = client.post(
            f"{BASE_URL}/files/upload",
            headers=CAND_HEADERS,
            files={"file": ("spoof.docx", _make_plain_zip(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        print(f"reject_plain_zip_as_docx: {r_fake_docx.status_code}")
        assert r_fake_docx.status_code == 400

        r_fake_pdf = client.post(
            f"{BASE_URL}/files/upload",
            headers=CAND_HEADERS,
            files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
        )
        print(f"reject_fake_pdf: {r_fake_pdf.status_code}")
        assert r_fake_pdf.status_code == 400

        r_oversize = client.post(
            f"{BASE_URL}/files/upload",
            headers=CAND_HEADERS,
            files={"file": ("big.pdf", b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024), "application/pdf")},
        )
        print(f"reject_over_10mb: {r_oversize.status_code}")
        assert r_oversize.status_code == 400

        # 4. Resumable upload (> 4 MB) + SHA-256 download match
        big_pdf = b"%PDF-1.4\n" + b"A" * (5 * 1024 * 1024)
        expected_sha = hashlib.sha256(big_pdf).hexdigest()
        r_big = client.post(
            f"{BASE_URL}/files/upload",
            headers=CAND_HEADERS,
            files={"file": ("poc-verify-5mb.pdf", big_pdf, "application/pdf")},
            timeout=120.0,
        )
        print(f"resumable_5mb_upload: {r_big.status_code}")
        assert r_big.status_code == 201, r_big.text
        big_id = r_big.json()["id"]
        created_file_ids.append(big_id)

        r_dl = client.get(f"{BASE_URL}/files/{big_id}/download", headers=CAND_HEADERS, timeout=120.0)
        assert r_dl.status_code == 200
        dl_sha = hashlib.sha256(r_dl.content).hexdigest()
        print(f"resumable_5mb_download_sha_match: {dl_sha == expected_sha} ({len(r_dl.content)} bytes)")
        assert dl_sha == expected_sha

        # 5. Identical filenames (AC11)
        r_dup1 = client.post(f"{BASE_URL}/files/upload", headers=CAND_HEADERS, files={"file": ("resume.pdf", pdf_bytes, "application/pdf")})
        r_dup2 = client.post(f"{BASE_URL}/files/upload", headers=CAND_HEADERS, files={"file": ("resume.pdf", pdf_bytes, "application/pdf")})
        assert r_dup1.status_code == 201 and r_dup2.status_code == 201
        d1, d2 = r_dup1.json(), r_dup2.json()
        created_file_ids.extend([d1["id"], d2["id"]])
        print(f"identical_filenames_distinct_ids: {d1['provider_file_id'] != d2['provider_file_id']} storage_distinct: {d1['storage_filename'] != d2['storage_filename']}")
        assert d1["provider_file_id"] != d2["provider_file_id"]

        # 6. Idempotency-Key (AC13)
        idem = f"poc-verify-{uuid.uuid4()}"
        idem_headers = {**CAND_HEADERS, "Idempotency-Key": idem}
        ri1 = client.post(
            f"{BASE_URL}/candidates",
            headers=idem_headers,
            data={"name": "poc-verify-idem", "email": "idem@example.com", "contact_number": "111"},
            files={"resume": ("idem.pdf", pdf_bytes, "application/pdf")},
        )
        ri2 = client.post(
            f"{BASE_URL}/candidates",
            headers=idem_headers,
            data={"name": "poc-verify-idem", "email": "idem@example.com", "contact_number": "111"},
            files={"resume": ("idem.pdf", pdf_bytes, "application/pdf")},
        )
        assert ri1.status_code == 201 and ri2.status_code == 201
        assert ri1.json()["id"] == ri2.json()["id"]
        created_file_ids.append(ri1.json()["file"]["id"])
        print("idempotency_replay_dedup: True")

        # 7. New library routes
        rc = client.get(f"{BASE_URL}/files/provider/check", headers=CAND_HEADERS)
        rm = client.get(f"{BASE_URL}/files/{big_id}/provider-metadata", headers=CAND_HEADERS)
        rl = client.get(f"{BASE_URL}/files/provider/list", headers=ADMIN_HEADERS)
        print(f"provider_routes: check={rc.status_code}, meta={rm.status_code}, list={rl.status_code}")
        assert rc.status_code == 200 and rm.status_code == 200 and rl.status_code == 200

        _cleanup(client, created_file_ids)
        print(f"cleanup_complete: {len(created_file_ids)} files deleted")


def run_benchmarks() -> None:
    print("\n=== OneDrive Benchmarks ===")
    bench_ids: list[str] = []
    with httpx.Client(timeout=120.0) as client:
        for label, size_bytes in [
            ("100KB", 100 * 1024),
            ("1MB", 1024 * 1024),
            ("5MB_resumable", 5 * 1024 * 1024),
        ]:
            payload = b"%PDF-1.4\n" + b"B" * (size_bytes - 9)
            t0 = time.perf_counter()
            up = client.post(
                f"{BASE_URL}/files/upload",
                headers=CAND_HEADERS,
                files={"file": (f"poc-verify-bench-{label}.pdf", payload, "application/pdf")},
            )
            t_up = time.perf_counter() - t0
            assert up.status_code == 201, up.text
            fid = up.json()["id"]
            bench_ids.append(fid)

            t1 = time.perf_counter()
            dl = client.get(f"{BASE_URL}/files/{fid}/download", headers=CAND_HEADERS)
            t_dl = time.perf_counter() - t1
            assert dl.status_code == 200
            mb = len(payload) / (1024 * 1024)
            print(f"{label}: upload={t_up:.2f}s ({mb / t_up:.2f} MB/s), download={t_dl:.2f}s ({mb / t_dl:.2f} MB/s)")

        # Concurrent 3 x 500 KB
        payload_500k = b"%PDF-1.4\n" + b"C" * (500 * 1024 - 9)

        def _one(idx: int) -> tuple[int, float, str | None]:
            t_s = time.perf_counter()
            with httpx.Client(timeout=60.0) as c:
                r = c.post(
                    f"{BASE_URL}/files/upload",
                    headers=CAND_HEADERS,
                    files={"file": (f"poc-verify-conc-{idx}.pdf", payload_500k, "application/pdf")},
                )
            dt = time.perf_counter() - t_s
            return r.status_code, dt, (r.json()["id"] if r.status_code == 201 else None)

        t_wall_start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            results = list(ex.map(_one, [1, 2, 3]))
        t_wall = time.perf_counter() - t_wall_start
        for code, dt, fid in results:
            if fid:
                bench_ids.append(fid)
        ok_count = sum(1 for code, _, _ in results if code == 201)
        print(f"concurrent_3x500KB: wall={t_wall:.2f}s, ok={ok_count}/3, statuses={[r[0] for r in results]}, per_file={[round(r[1], 2) for r in results]}")

        _cleanup(client, bench_ids)
        print(f"benchmark_cleanup_complete: {len(bench_ids)} files deleted")


if __name__ == "__main__":
    run_live_api_verification()
    run_benchmarks()

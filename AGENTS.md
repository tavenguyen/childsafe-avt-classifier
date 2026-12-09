# AGENTS.md

Hướng dẫn cho agent khi làm việc trong workspace `/usr/src/app`.

## Bối cảnh

- Đây là workspace nghiên cứu về phát hiện nội dung không phù hợp cho trẻ em, phát hiện bạo lực đa phương thức, VideoMAE và MulT.
- Bài báo khoa học nằm trong `papers/`.
- Workspace là git repo. Được chạy `git add` và `git commit` sau khi viết xong thay đổi; không chạy `git init`, `git push` hay `git commit --amend`.
- Commit message theo `caveman-commit` (Conventional Commits).
- Skills được cài **project-local** tại `.agents/skills/`; chỉ có hiệu lực khi session chạy trong `/usr/src/app` hoặc thư mục con.

## Ngôn ngữ

- Mặc định trả lời và viết tài liệu bằng **tiếng Việt**.
- Giữ nguyên thuật ngữ kỹ thuật, tên hàm/biến, tên thư viện, commit message, thông báo lỗi và code.
- Không dịch nội dung file `SKILL.md`; chỉ áp dụng hướng dẫn của skill.

## Skills đã cài

| Skill | Dùng khi | Lưu ý |
|---|---|---|
| `documentation-writer` | Viết/sửa tài liệu kỹ thuật: tutorial, how-to, reference, explanation | Theo khung Diátaxis; xác định loại tài liệu + đối tượng đọc trước khi viết |
| `doc-coauthoring` | Tài liệu lớn: spec, design doc, RFC, proposal, decision doc | Quy trình 3 bước: gom ngữ cảnh → tinh chỉnh → kiểm tra bằng người đọc mới |
| `create-readme` | Tạo/cập nhật `README.md` cho project | Ngắn gọn, GFM, không lạm dụng emoji, không nhồi LICENSE/CONTRIBUTING/CHANGELOG |
| `python-anti-patterns` | Review code Python trước khi merge | Checklist BAD/GOOD; ưu tiên lỗi đúng đắn, bảo mật, hiệu năng |
| `code-review-excellence` | Review PR nói chung, chuẩn hoá feedback | Phân loại blocker/major/minor/nit; góp ý cụ thể, không bắt bẻ style vặt |
| `clean-code` | Viết code mới, refactor, xử lý code smell | Có thang điểm 0–10; đọc `references/` khi cần chi tiết |
| `caveman-commit` | Sinh commit message | Conventional Commits; skill chỉ sinh message, agent tự chạy `git commit` (không push) |
| `humanizer-vi` | Soát/sửa văn phong AI cho tiểu luận, báo cáo, tóm tắt paper, README | Hỏi mode trước khi sửa (soát / sửa nhẹ / viết lại); giữ fact, citation, thuật ngữ; không auto-apply. Dùng cùng upstream `humanizer` (blader) |
| `python-core-idioms` | Viết/chuẩn hoá code Core Python (Python 3.10–3.13): data model, iterators, typing, decorators, concurrency | Tập trung mẫu Pythonic tích cực; đối chiếu `python-anti-patterns` khi review |
| `python-oop-modules` | Thiết kế class, `dataclass`, `Protocol`/`ABC`, composition, DI và kiến trúc `src/` layout | Tránh Java-ization và circular import; giữ `__init__.py` mỏng |
| `python-frameworks` | Dựng FastAPI + Pydantic v2, `pydantic-settings`, Typer CLI, SQLAlchemy 2.0 async, test `httpx` | Dùng `lifespan`, `ASGITransport`, `Semaphore` + `timeout` khi serving ML |
| `python-data-science` | EDA, tiền xử lý bảng/manifest bằng NumPy, Pandas 2.x, Polars, DuckDB, Matplotlib/Seaborn | Bật CoW, giữ `NA`/`null` cho nhãn chưa gán, chống data leakage; phối hợp `dataset-audit` |
| `python-ml-libraries` | Huấn luyện/đánh giá PyTorch 2.x, Scikit-learn, Hugging Face, `faster-whisper`, ONNX Runtime | Masked loss cho nhãn `unknown`, Macro PR-AUC/F-beta, `safetensors`/`weights_only=True` |
| `python-secure-coding` | Lập trình Python an toàn theo OWASP/CWE: injection, deserialization, path/archive, SSRF, crypto/secrets, ReDoS và SAST | Phối hợp `python-anti-patterns` khi review; chạy Ruff `S`, `bandit`, `pip-audit` |
| `3b1b-diagram-style` | Vẽ/nâng cấp hình minh họa khoa học máy tính & toán học bằng Python | Nền `#000000`, bảng màu Manim, `mathtext.fontset='cm'`, cầu nối `ConnectionPatch`, callout chuẩn |

## Quy tắc định tuyến

1. Yêu cầu về tài liệu kỹ thuật → `documentation-writer`; nếu là spec/design doc dài → thêm `doc-coauthoring`.
2. Yêu cầu viết README → `create-readme`.
3. Review code Python → `python-anti-patterns` + `code-review-excellence`.
4. Viết/refactor code → `clean-code`.
5. Sinh commit message → `caveman-commit`; chạy `git commit` sau khi xong việc, không chạy `git push`.
6. Khi hai skill chồng lấn: `clean-code` cho *viết/refactor*, `code-review-excellence` cho *review*.
7. Soát/sửa văn phong tài liệu học tập → `humanizer` + `humanizer-vi`; hỏi mode (soát / sửa nhẹ / viết lại) trước khi sửa.
8. Viết/tối ưu code Core Python → `python-core-idioms` (+ `clean-code` khi cần refactor).
9. Thiết kế class, interface hoặc tổ chức package `src/` → `python-oop-modules`.
10. Dựng API service, ML serving, CLI hoặc DB async → `python-frameworks`.
11. EDA, xử lý bảng/manifest lớn hoặc vẽ biểu đồ → `python-data-science` (kèm `dataset-audit` khi kiểm tra manifest huấn luyện).
12. Viết training loop, custom loss, evaluation/calibration hoặc inference runtime ML → `python-ml-libraries`.
13. Xử lý input ngoài, `subprocess`, deserialization/checkpoint, path/archive, outbound HTTP/SSRF, secrets/crypto hoặc review bảo mật Python → `python-secure-coding` (+ `python-anti-patterns`).

## Quy ước output

- Markdown GFM, heading rõ ràng, code fence có nhãn ngôn ngữ.
- Tài liệu: nêu loại tài liệu, đối tượng đọc, mục tiêu; kết luận trước, chi tiết sau.
- Review: trích số dòng, mức độ nghiêm trọng, đề xuất fix kèm code cụ thể.
- Clean code: chấm điểm theo rubric, chỉ sửa trong phạm vi được yêu cầu, giữ nguyên comment về lý do/bảo mật/license.
- Commit: subject ≤ 50 ký tự (tối đa 72), thì mệnh lệnh, không dấu chấm cuối; body chỉ khi cần giải thích "why", breaking change hoặc migration.
- Humanizer: mode soát trả bảng `Vị trí | Mẫu | Mức | Gợi ý` + mục "Cần kiểm lại"; mode sửa trả bản sửa + bảng thay đổi + "Cần kiểm lại".
- Không dùng emoji trừ khi được yêu cầu rõ.

## Guardrails

- Không bịa API, số liệu hay kết quả; đánh dấu `[?]` khi chưa kiểm chứng.
- Được chạy `git add` và `git commit` sau khi viết xong thay đổi. Không chạy `git push`, `git commit --amend`, `git rebase` — push do người dùng tự làm.
- Không đọc, ghi hoặc gửi secrets, token, nội dung `.env` ra ngoài.
- Không commit hoặc đẩy lên repo công khai dữ liệu thô (`.mp4`, `.wav`), tensor trích xuất (`.pt`, `.npy`) hay file nhãn gốc của 4 bộ dữ liệu nghiên cứu (đã chặn trong `.gitignore`; xem `docs/datasets-and-citations.md`).
- Trước khi dùng skill mới hoặc sau khi cập nhật: đọc lại `SKILL.md` và kiểm tra thay đổi.
- Không tự cài global; mọi skill giữ trong `.agents/skills/` của project.
- Humanizer chỉ chạy khi được gọi; không tự sửa chat hay tài liệu khác.
- Không dùng humanizer để né kiểm tra AI; không hứa "qua detector".

## Bảo trì skills

```bash
npx skills@1.9.0 list                 # xem skill đã cài
npx skills@1.9.0 check                # kiểm tra cập nhật
npx skills@1.9.0 update               # cập nhật
npx skills@1.9.0 remove -a opencode <skill-id>   # gỡ
```

- `skills-lock.json` pin commit + hash; commit file này cùng `.agents/skills/`.
- Sau khi cài/cập nhật, dùng `/reload` trong OpenCode nếu danh sách skill chưa làm mới.

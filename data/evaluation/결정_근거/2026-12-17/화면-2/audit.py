"""고정된 판의 주소 선언·역할별 메뉴·받은함 필터를 읽어요. 브라우저는 실행하지 않아요."""
import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("--repo", required=True)
    p.add_argument("--revision", default="ad2958df")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    def read(path):
        return subprocess.check_output(["git", "-C", a.repo, "show", f"{a.revision}:{path}"], text=True)
    paths = ["apps/web/src/" + x for x in ["app/router.tsx", "layouts/StaffLayout.tsx", "layouts/ParentLayout.tsx",
             "features/common/Guard.tsx", "config/features.ts", "domain/status.ts", "features/inbox/InboxPage.tsx",
             "features/teacher/SoonPage.tsx", "features/parent/ParentFeaturePages.tsx", "features/inbox/CardDetail.tsx"]]
    sources = {x: read(x) for x in paths}
    router = sources[paths[0]]
    imports = dict(re.findall(r'import\s+\{\s*(\w+)\s*\}\s+from\s+"(@/[^\"]+)"', router))
    imports.update({"ParentBusPage": "@/features/parent/ParentFeaturePages", "ParentConsultationsPage": "@/features/parent/ParentFeaturePages"})
    tracked = set(subprocess.check_output(["git", "-C", a.repo, "ls-tree", "-r", "--name-only", a.revision], text=True).splitlines())
    role, routes = "공통", []
    for no, line in enumerate(router.splitlines(), 1):
        match = re.search(r'path:\s*"([^\"]+)"', line)
        if not match:
            continue
        path = match.group(1)
        if path in ("/teacher", "/director", "/parent"):
            role = {"/teacher": "담임", "/director": "원장", "/parent": "보호자"}[path]
            continue
        group = role if not path.startswith("/") and path != "*" else "공통"
        full = {"담임": "/teacher/", "원장": "/director/", "보호자": "/parent/"}.get(group, "") + path
        comps = re.findall(r"<([A-Z]\w*)", line)
        comp = next((x for x in comps if x not in ("Guard", "Navigate")), None)
        target = re.search(r'<Navigate to="([^\"]+)"', line)
        kind = "오류 안내" if path == "*" else "조건부 화면" if "SHOW_OPTIONAL_FEATURES ?" in line else "주소 이동" if comp is None else "준비 안내" if comp == "SoonPage" else "화면 선언"
        if comp and comp in imports:
            module = "apps/web/src/" + imports[comp][2:]
            candidates = [module + ext for ext in (".tsx", ".ts", "/index.tsx", "/index.ts")]
            exists = next((x for x in candidates if x in tracked), None)
            assert exists, (comp, candidates)
        else:
            exists = None
        routes.append({"role": group, "path": full, "kind": kind, "component": comp, "component_file": exists,
                       "fallback": target.group(1) if target else None, "source": f"{paths[0]}:{no}", "declaration": line.strip()})
    filters_source = sources["apps/web/src/domain/status.ts"]
    block = filters_source.split("export const INBOX_FILTERS = [", 1)[1].split("] as const", 1)[0]
    filters = [{"key": k, "label": v} for k, v in re.findall(r'key: "([^\"]+)", label: "([^\"]+)"', block)]
    assert len(filters) == 6
    result = {"revision": subprocess.check_output(["git", "-C", a.repo, "rev-parse", a.revision], text=True).strip(),
              "kind": "정적 코드 대조", "browser_checked": False, "task_time_measured": False,
              "routes": routes, "path_declaration_count": len(routes), "role_counts": dict(Counter(x["role"] for x in routes)),
              "inbox_filters": filters, "sources": [{"path": p, "sha256": hashlib.sha256(t.encode()).hexdigest()} for p, t in sources.items()]}
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    lines = ["역할별 주소 선언을 모았어요. 주소 이동·조건부 화면·준비 안내를 함께 표시했어요. 실제 화면 수나 작업 성공 수는 아니에요. [원본](results.json)", "",
             "| 역할 | 주소 | 코드가 정한 동작 | 화면 파일 | 근거 |", "| --- | --- | --- | --- | --- |"]
    for r in routes:
        behavior = r["kind"] + (f" · 조건 밖 이동: `{r['fallback']}`" if r["kind"] == "조건부 화면" else f" · `{r['fallback']}`" if r["fallback"] else "")
        lines.append(f"| {r['role']} | `{r['path']}` | {behavior} | `{r['component_file']}` | A `{r['source']}` |".replace("`None`", "—"))
    (out / "routes.md").write_text("\n".join(lines) + "\n")
    print(f"[TEST] screen_inventory_ok paths={len(routes)} role_counts={result['role_counts']} inbox_filters={len(filters)}")


if __name__ == "__main__":
    main()

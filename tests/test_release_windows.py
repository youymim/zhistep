"""All external endpoints are mocked. Never create a tag, Release or workflow run."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import release_windows as release
from scripts.release_files import check_files, filenames


class WindowsRelease(unittest.TestCase):
    def setUp(self):
        self.head = "a" * 40
        self.item = dict(sha=self.head, version="0.12.1", status="build", run="1", attempt="1")
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.names = filenames(self.item["version"])
        sums = ""
        for name, fixture in zip(self.names, (b"MZexample", b"PK\x03\x04example")):
            (self.folder / name).write_bytes(fixture)
            sums += hashlib.sha256(fixture).hexdigest() + "  " + name + "\n"
        (self.folder / self.names[-1]).write_bytes(sums.encode())
        self.records = check_files(self.folder, self.item["version"])
        self.assets = [dict(name=n, state="uploaded", browser_download_url=(
            release.WEB + "/releases/download/v0.12.1/" + n), **info) for n, info in self.records.items()]
        self.post = dict(tag_name="v0.12.1", draft=False, prerelease=True, target_commitish=self.head,
                         body=f"<!-- zhistep {self.head} 1 1 -->", assets=self.assets, id=123,
                         author={"login": "github-actions[bot]"})
        self.enterContext(patch.dict(os.environ, dict(DRY_RUN="false", REQUIRE_SIGNATURE="false")))
        self.api = self.enterContext(patch.object(release, "api", side_effect=AssertionError("Unexpected API write")))
        self.enterContext(patch.object(release, "git", return_value=self.head))

    def test_gates_and_pinned_actions(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/release-windows.yml"
        workflow = path.read_text(encoding="utf-8")
        self.assertIn("queue: max", workflow)
        self.assertIn("needs.build.result == 'success' && inputs.build_only != true", workflow)
        self.assertIn("branches: [main]", workflow)
        self.assertEqual(workflow.count("contents: write"), 1)
        self.assertEqual(workflow.count("actions/download-artifact@"), 1)
        self.assertIn("run-id: ${{ matrix.item.run }}", workflow.split("  publish:")[1])
        for line in workflow.splitlines():
            if "uses:" in line:
                self.assertRegex(line, r"actions/[\w-]+@[a-f0-9]{40} # v")

    def test_docs_and_mixed_prompt(self):
        files = ["STATUS.md", "GPT-开发任务书.md", "AGENTS.md", "docs/Windows桌面版.md", "DeepSeek-互动授课.txt"]
        self.assertFalse(release.app_change(files))
        for path in ["prompts/lesson.txt", "prompts/base.txt", "schemas/lesson.json", "desktop/windows/build.py",
                     "classroom/static/app.js", "requirements.lock", "scripts/windows_ci.py"]:
            self.assertTrue(release.app_change(files + [path]))

    def test_queue_three_pushes_multiple_commits_and_replay(self):
        a, b, c, d = [x * 40 for x in "abcd"]
        runs = [dict(head_sha=sha, conclusion=state) for sha, state in (
            (d, None), (c, "cancelled"), (a, None))]
        self.assertEqual(list(release.candidates([a, b, c, d], runs, d, c)),
                         [(a, release.BASE), (c, a), (d, c)])
        used, mapped = release.index_versions([], [], [])
        with self.assertRaises(ValueError):
            release.allocate("0.12.0", a, used, mapped)
        self.assertEqual([release.allocate("0.12.1", s, used, mapped) for s in (a, c, d, c)],
                         ["0.12.1", "0.12.2", "0.12.3", "0.12.2"])
        self.assertEqual(release.allocate("0.15.0", b, used, mapped), "0.15.0")

    def test_pending_tags_and_drafts(self):
        reservation = dict(name=f"reservation-{self.head}-0.13.5-1", workflow_run=dict(
            head_branch="main", head_repository_id=1, repository_id=1))
        used, mapped = release.index_versions(["v0.13.3"], [dict(tag_name="v0.13.4", draft=True)], [reservation])
        self.assertEqual(release.allocate("0.12.1", self.head, used, mapped), "0.13.5")
        self.assertEqual(release.allocate("0.12.1", "c" * 40, used, mapped), "0.13.6")
        with self.assertRaises(ValueError):
            release.index_versions([], [self.post], [reservation])
        collision = dict(reservation, name=f"reservation-{'b' * 40}-0.13.5-2")
        with self.assertRaisesRegex(ValueError, "different commits"):
            release.index_versions([], [], [reservation, collision])

    def decide(self, history, start, files, posts=(), states=None, **options):
        output = self.folder / "actions-output"
        output.write_text("", encoding="utf-8")
        env = dict(GITHUB_SHA=history[-1], BEFORE=start, GITHUB_RUN_ATTEMPT="2",
                   GITHUB_RUN_ID="25", GITHUB_OUTPUT=str(output), GITHUB_EVENT_NAME="push",
                   RECOVER_SHA="")
        events = [dict(head_sha=sha, conclusion=status) for sha, status in (states or {}).items()]

        def local_git(cmd, *args):
            if cmd == "diff":
                self.assertEqual(args[:3], ("--name-only", "-z", "--no-renames"))
                return "\0".join(files[args[-2:]]) + "\0"
            return {"rev-parse": history[-1], "rev-list": "\n".join(history),
                    "tag": "", "show": 'BASE_VERSION = "0.12.1"'}[cmd]

        with patch.dict(os.environ, env | options), patch.object(release, "git", side_effect=local_git), \
                patch.object(release, "pages", side_effect=[events, posts, []]):
            release.decision()
        self.api.assert_not_called()
        return json.loads(output.read_text(encoding="utf-8").removeprefix("items="))

    def test_actual_push_plan_and_missing_before(self):
        # The middle commit is not its own push. Include runtime prompt changes on either commit.
        a, b = "c" * 40, self.head
        files = {(release.BASE, b): ["prompts/turn.txt", "STATUS.md"]}
        for before in (release.BASE, "", "0" * 40):
            self.assertEqual(self.decide([a, b], before, files), [self.item | dict(run="25", attempt="2")])
        self.assertEqual(self.decide([a, b], a, {(a, b): ["STATUS.md"]}), [])
        with self.assertRaises(ValueError):
            self.decide([a, b], a, files, RECOVER_SHA="f" * 40)

    def test_draft_recovery_dry_run_and_cancelled_push_already_recovered(self):
        a, b = self.head, "b" * 40
        files = {(release.BASE, a): ["contracts.py"], (a, b): ["README.md"]}
        draft = dict(self.post, draft=True)
        self.assertEqual(self.decide([a], release.BASE, files, [draft]),
                         [self.item | {"status": "draft"}])
        self.assertEqual(self.decide([a], release.BASE, files, [draft], DRY_RUN="true"),
                         [self.item | dict(run="25", attempt="2")])
        self.assertEqual(self.decide([a, b], a, files, [self.post], {a: "cancelled"}), [])
        self.assertEqual(self.decide([a], release.BASE, files, [self.post]),
                         [self.item | {"status": "published"}])

    def test_reject_legacy_dry_run_signing_and_conflicts(self):
        with self.assertRaises(ValueError):
            release.publish(dict(self.item, version="0.12.0"), self.folder)
        for name in ("DRY_RUN", "REQUIRE_SIGNATURE"):
            with patch.dict(os.environ, {name: "True"}), self.assertRaises(ValueError):
                release.publish(self.item, self.folder)
        with patch.object(release, "tag_target", return_value="b" * 40), self.assertRaises(ValueError):
            release.publish(self.item, self.folder)
        for post in (dict(self.post, body=""), dict(self.post, author={"login": "other"})):
            with self.assertRaises(ValueError):
                release.check_owner(post, self.head)
        self.api.assert_not_called()

    def test_failure_or_unexpected_payload_cannot_publish(self):
        with patch.object(release, "tag_target", return_value=None), patch.object(release, "pages", return_value=[]):
            unexpected = self.folder / "extra"
            unexpected.write_bytes(b"test")
            with self.assertRaises(ValueError):
                release.publish(self.item, self.folder)
            unexpected.unlink()
            (self.folder / self.names[0]).write_bytes(b"MZmutated")
            with self.assertRaises(ValueError):
                release.publish(self.item, self.folder)
        self.api.assert_not_called()

    def test_partial_draft_only_missing_assets(self):
        self.api.side_effect = [None, None, dict(self.post, draft=True), self.post]
        draft = dict(self.post, assets=self.assets[:1], draft=True)
        with patch.object(release, "tag_target", return_value=self.head):
            release.upload(draft, self.folder, self.records)
        self.assertEqual(self.api.call_count, 4)
        self.assertFalse(any(self.names[0] in c.args[0] for c in self.api.call_args_list))
        self.assertEqual(self.api.call_args.args[2], dict(draft=False, prerelease=True, make_latest="false"))
        self.assets[0]["size"] += 1
        with self.assertRaises(ValueError):
            release.upload(draft, self.folder, self.records)

    def test_first_publish_and_concurrent_tag_change(self):
        draft = dict(self.post, assets=[], draft=True)
        self.api.side_effect = [draft]
        with patch.object(release, "pages", return_value=[]), \
                patch.object(release, "tag_target", side_effect=[None, "b" * 40, "b" * 40]):
            with self.assertRaisesRegex(ValueError, "Unexpected tag"):
                release.publish(self.item, self.folder)
        self.assertEqual(self.api.call_count, 1)
        self.api.reset_mock()
        self.api.side_effect = [draft, None, None, None, None, dict(self.post, draft=True), self.post]
        with patch.object(release, "pages", return_value=[]), \
                patch.object(release, "tag_target", side_effect=[None, None, self.head, self.head, self.head]), \
                patch.object(release, "anonymous", return_value=({}, self.records)), \
                patch.object(release, "writeback") as docs:
            release.publish(self.item, self.folder)
        calls = self.api.call_args_list
        self.assertTrue(calls[0].args[2]["draft"])
        self.assertEqual(calls[1].args, ("git/refs", "POST", {"ref": "refs/tags/v0.12.1", "sha": self.head}))
        self.assertEqual({c.args[0].split("name=")[1] for c in calls[2:5]}, set(self.names))
        self.assertEqual(calls[-1].args, ("releases/123", "PATCH",
                                         dict(draft=False, prerelease=True, make_latest="false")))
        docs.assert_called_once_with(self.head, "0.12.1", {}, self.records, "1")

    def test_lagging_tag_and_asset_reads_do_not_repeat_writes(self):
        draft = dict(self.post, draft=True, assets=[])
        self.api.side_effect = [draft, None, None, None, None, dict(draft, assets=self.assets[:1]),
                                dict(draft, assets=self.assets), self.post]
        with (patch.object(release, "pages", return_value=[]),
              patch.object(release, "tag_target", side_effect=[None]*4 + [self.head]*3),
              patch.object(release.time, "sleep") as wait,
              patch.object(release, "anonymous", return_value=({}, self.records)),
              patch.object(release, "writeback") as docs):
            release.publish(self.item, self.folder)
        urls = [c.args[0] for c in self.api.call_args_list]
        self.assertEqual(urls.count("git/refs"), 1)
        self.assertEqual(sum("assets?" in path for path in urls), 3)
        self.assertEqual(wait.call_count, 3)
        docs.assert_called_once()

    def test_tag_absent_or_conflicting_after_creation_never_uploads(self):
        for found in (None, "b"*40):
            self.api.reset_mock()
            self.api.side_effect = [dict(self.post, draft=True, assets=[]), None]
            with (patch.object(release, "pages", return_value=[]),
                  patch.object(release, "tag_target", side_effect=[None, None] + [found]*10),
                  patch.object(release.time, "sleep") as wait,
                  self.assertRaisesRegex(ValueError, "tag")):
                release.publish(self.item, self.folder)
            self.assertEqual(self.api.call_count, 2)
            if found:
                wait.assert_not_called()
            else:
                self.assertTrue(1 <= wait.call_count <= 5)

    def test_uncertain_create_result_is_read_back_without_second_post(self):
        for problem in (TimeoutError(), release.HTTPError("test", 422, "", {}, None)):
            self.api.reset_mock()
            self.api.side_effect = [problem]
            with (patch.object(release, "tag_target", side_effect=[None, TimeoutError(), self.head]),
                  patch.object(release.time, "sleep") as wait):
                release.ensure_tag("v0.12.1", self.head)
            self.assertEqual(self.api.call_count, 1)
            wait.assert_called_once()
        self.api.side_effect = [release.HTTPError("test", 403, "", {}, None)]
        with patch.object(release, "tag_target", return_value=None), self.assertRaises(release.HTTPError):
            release.ensure_tag("v0.12.1", self.head)

    def test_missing_assets_time_out_without_reupload_and_bad_digest_fails_fast(self):
        draft = dict(self.post, draft=True)
        for asset, retry in [(self.assets[0], True), (dict(self.assets[0], digest="sha256:bad"), False)]:
            self.api.reset_mock()
            self.api.side_effect = [dict(draft, assets=[asset])]*6
            with patch.object(release.time, "sleep") as wait, self.assertRaises(ValueError):
                release.upload(draft, self.folder, self.records)
            self.assertEqual(wait.call_count, 4 if retry else 0)
            self.assertTrue(all(c.args == ("releases/123",) for c in self.api.call_args_list))

    def test_revalidate_tag_and_draft_before_publication(self):
        draft = dict(self.post, draft=True)
        for post, tag in [(draft, "b"*40), (dict(draft, target_commitish="c"*40), self.head),
                          (dict(draft, tag_name="v0.12.2"), self.head)]:
            self.api.reset_mock()
            self.api.side_effect = [post]
            with patch.object(release, "tag_target", return_value=tag), self.assertRaises(ValueError):
                release.upload(draft, self.folder, self.records)
            self.assertEqual(self.api.call_count, 1)

    def test_anonymous_verification_and_mismatch(self):
        def download(url, timeout):
            self.assertIsInstance(url, str)
            result = io.BytesIO((self.folder / url.split("/")[-1]).read_bytes())
            result.status = 200
            result.headers = self.headers
            return result

        from email.message import Message
        self.headers = Message()
        with patch.object(release, "urlopen", side_effect=download):
            links, records = release.anonymous(self.post, "0.12.1")
            self.assertEqual(records, self.records)
            self.assertEqual(list(links), self.names)
            self.headers["Content-Type"] = "text/html"
            with self.assertRaises(ValueError):
                release.anonymous(self.post, "0.12.1")
        self.api.assert_not_called()

    def test_public_retry_does_not_upload_or_modify_tag(self):
        with patch.object(release, "pages", return_value=[self.post]), \
                patch.object(release, "tag_target", return_value=self.head), \
                patch.object(release, "anonymous", side_effect=[OSError(), ({}, {}), ({}, {})]), \
                patch.object(release, "writeback", side_effect=[OSError(), None]) as docs:
            for _ in range(2):
                with self.assertRaises(OSError):
                    release.publish(self.item, self.folder)
            release.publish(self.item, self.folder)
            self.assertEqual(docs.call_count, 2)
        self.api.assert_not_called()

    def test_safe_writeback(self):
        text = f"title\n{release.START}\n待发布\n{release.END}\nnew user edits"
        new = release.replace_block(text, "updated", "0.12.3")
        self.assertIn("new user edits", new)
        self.assertEqual(release.replace_block(new, "earlier", "0.12.2"), new)
        self.assertEqual(release.replace_block(new, "updated", "0.12.3"), new)
        with self.assertRaises(ValueError):
            release.replace_block("user edit", "unwanted", "0.12.3")

# Helping out

## Your heater

The most useful thing you can bring is another heater. [Tell me](../../issues/new/choose) whether it works, half works or says something else. All three help.

**Unplug the maker's dongle before you record a log that you want to post.** The dongle's own key for the maker's cloud can be in it. And please leave out serial numbers.

## The code

```bash
tests/run.sh                         # seconds, needs g++ or clang++
pip install -r requirements.txt -r dashboard/requirements.txt -r requirements-dev.txt
python3 tests/end_to_end.py          # a few minutes: pretend heater, firmware and dashboard
python3 tests/test_history.py        # seconds, the saved history
playwright install chromium webkit
python3 tests/test_page.py           # a minute or two, the page in real browsers
python3 tests/check_repo.py          # links, photos with hidden data, the changelog
```

GitHub runs these and a few more on every pull request, and builds all the firmwares for the real chip.

- **Nothing in here may send anything to a heater.** I won't merge code that does. The README says why.
- `ruff format` lays out the Python, so you don't have to think about it.
- Changed how the page looks? `docs/images/screenshots.py` takes the pictures for the docs again.
- Found a bug? A test that fails without your fix is worth as much as the fix.
- Keep the words plain. Not everybody who reads them is a programmer.

## Making a release

1. Put the new version at the top of [CHANGELOG.md](CHANGELOG.md), with its date.
2. Open [Actions, Release](../../actions/workflows/release.yml), press "Run workflow" and type the number, like `0.2.0`.
3. GitHub runs every test, builds the ready-made file and prepares a draft under [Releases](../../releases).
4. Flash that file onto a real board and see that it starts, joins the Wi-Fi and shows its page.
5. Press Publish. That makes the tag as well.

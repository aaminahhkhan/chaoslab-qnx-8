# Red: after the older phase tools were moved out of the README into docs/legacy_tools.md, the link test failed on a markdown link to an untracked run folder
# (the same link had only resolved on the author's machine, where results/ exists; a fresh clone would have had a dead link):
FAIL: test_markdown_links_resolve (test_docs_links.DocLinkTests.test_markdown_links_resolve)
AssertionError: False is not true : legacy_tools.md: results/runs/r2_v2_marked_load49_01/counterexample_starvation.json
ERROR: test_legacy_tools_come_after_the_tutorial (test_readme.FirstScreenTests.test_legacy_tools_come_after_the_tutorial)   # the README no longer holds those sections

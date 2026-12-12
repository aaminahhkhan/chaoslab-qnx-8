Red-before-green evidence (the project rules file, section 2). Files here are the failing outputs captured before each implementation.

Present:   s1 (re-run from reflog commit ff697bd), s6 loader, s6 blackbox adapter, qualified fix, S4 live view,
           audit fix 1, audit fix 2.
Not kept:  S2 (report), S3 (timeline) and the H1 probe target. Their tests and implementation went in one commit
           each (f17ed6b, c01d1af, 547e51c) and no red output was saved at the time. None is invented here.
Commits b049852 .. 6c89008 are single commits with tests and implementation together; history was not rewritten.

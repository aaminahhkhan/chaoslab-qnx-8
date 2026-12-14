"""Finds words that must not appear in the repository, without spelling them out: each lower-cased word is compared by its
SHA-256 to a stored list. Used by tests that scan files or generated text. Words are whole tokens (letters and hyphens), so a
hex string or a longer word that merely contains one does not match."""
import hashlib
import re

BANNED_SHA256 = frozenset("""
0cab1c9617404faf2b24e221e189ca5945813e14d3f766345b09ca13bbe28ffc
1223204fb6437b1599c5eca373379df11fd28799c3191191fc9968009d3a7160
32e83e92d45d71f69dcf9d214688f0375542108631b45d344e5df2eb91c11566
3ea125d0bff386e6754b3782b300016fc79a9cf8f8669c0a5c3db64467ddb681
487b91042c7cf27a19e23ea8699f5f354b1a0c3af9e418138dc6150d830f970d
57de4cf40144bdf7d00010f2f5557a7d642c2b9705309bfade167dd313e2ca93
5c59d0c160a320ec01794f14cfe4002412d87c53753320412e3fd20c77e04cbc
5d72436256ada53828b51895a94bb8489e9f1ac4fe937a8024ef1594e7045ff6
60965168ce762e949600281ba6d01fee136e5b6e8257b1f216f9025ed324474c
6da624dba5235ba1f3901c904a78ea41debbfb0d8a488aeba7063dba508d9211
6e9ecebecad2741ac4d3603facccad42b232b1c088281b3973f6c62d2b1ef135
7d3194f79e645c42e4396dda38be04766810ec6a00d00aced3ffc2a0a1f1a9ef
88b8aef4914099110ddeb0d3cfcfb88cda6ea73c5857417f9468d2839bdceea5
9d434a9c2f6f67a627a55eb4ea05abac9a4142c8187761b5feacd2f13932e0d8
a39a7ffad4a3013f29da97b84f264337f234c1cf9b3c40c7c30c677a8a18609a
a56f3dbc3053cc78282ebb4360025187945043453f94099157496b76530a404d
c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131
c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d
""".split())

_TOKEN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z][A-Za-z-]*(?![A-Za-z0-9_-])")


def digest(word):
    return hashlib.sha256(word.lower().encode()).hexdigest()


def flagged(text, extra_sha256=()):
    """Return (line number, token) for every token whose hash is in the banned list or in extra_sha256."""
    bad = BANNED_SHA256 | frozenset(extra_sha256)
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in _TOKEN.finditer(line):
            token = match.group(0)
            parts = [token] + (token.split("-") if "-" in token else [])
            if any(digest(p) in bad for p in parts if p):
                found.append((number, token))
    return found

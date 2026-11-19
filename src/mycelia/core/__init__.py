"""The core: what MYCELIA knows about data, independent of any interface.

It holds the data model (sessions, campaigns, recordings, segments), the pin
types, the reader of the USNEA session format and the revision numbers of
every file format.

Boundary: the core imports nothing from the rest of MYCELIA and nothing from
Qt. Anything here must work in a script, a notebook or a test.
"""

# Unicode Windows worker import diagnostic compatibility

The first built portable ZIP (inner SHA
37ef179d3332ef9b875656cd3618a5803204dd85e43ef3b9831f081aa2f0c3c6,
21,133,204 bytes) failed fresh extracted Doctor on a Chinese path despite
actual importability. Exact independent diagnostic workflow 52289275574,
artifact 18046542830, SHA256 c004d3c02644953af8ddcae8412c65d7768ed4472b2def11de171bdaf5e7cdfa:
all six other checks passed. Original worker subprocess import succeeded,
then unnecessary print of `marketworld.__file__` failed under cp1252
UnicodeEncodeError. Same immutable ZIP, exact worker probe with UTF8 output
succeeded (diagnostic alternative only). No market launched.

Narrow host compatibility fix: worker subprocess performs the same real
`import marketworld` in the exact selected interpreter/environment, without
printing a Unicode install path. Only diagnostic decode uses errors=replace;
nonzero return code remains failure, required packages, disk, SQLite,
writability and other checks unchanged. Focused tests force cp1252/Chinese
import path and prove real import failure is still rejected. Do not force ASCII
paths or bypass Doctor.

Exact original host S is 0f733372a13e5a8f9928a3791f6064f0738170a7; this separate source child changes Doctor
only (plus tests/docs/workflow/attributes). T scripted board remains qualified
prior S; edition-selected engine/product source file map and pyproject unchanged,
this source compatibility revision is not a new competitive cohort. Fresh
rebuilt portable validation is separate and must retain Chinese install path,
real embedded import, actual reference entrant order/fill/ACK, no system Python
on app PATH, current verified unranked board and independent retained chain.

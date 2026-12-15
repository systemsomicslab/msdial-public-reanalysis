# Short archive placements

Interactive 0.5.79 can place a whole kept vendor container under a short folder
when its deposited path would exceed Console limits. The original member TSV
and its SHA-256 remain unchanged. Each exceptional archive extraction records
`placement_map` entries with archive, deposited member, source path and placed
path; ordinary extractions retain their previous shape.

The input gate follows this map for delivered inputs and checksum coverage.
It still verifies the deposited listing hash and archive checksum basis, and
does not upgrade archive-level verification to verification of individual raw
files. Missing, incorrect or unsafe mappings cannot cover a short-placed input.
This change does not authorize any campaign, pin, person answer or Console run.

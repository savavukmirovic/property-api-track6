"""The canary building: the one place its identifiers are written down.

1493 York Avenue, Manhattan. Verified against NYC Open Data (building footprints
5zhs-2jue: bin 1050350, base_bbl and mappluto_bbl 1015590019; PLUTO address
"1493 YORK AVENUE"). Import these instead of repeating the literals.
"""

from typing import Final

CANARY_BBL: Final = "1015590019"
CANARY_BIN: Final = "1050350"
CANARY_ADDRESS: Final = "1493 YORK AVENUE"
CANARY_LABEL: Final = "1493 YORK AVENUE, New York, NY, USA"  # as recorded from GeoSearch v2

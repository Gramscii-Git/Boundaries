# Natural Earth terms of use

`europe.geo.json` and `world.geo.json` are adapted from Natural Earth,
*Admin 0 – Map Units*, version 5.1.1 at 1:50m scale. Map Units preserves
separately coded territories that statistical providers expose independently.

The exact source archive is
<https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_map_units.zip>,
SHA-256
`f449ec126985e5aab30aea4b439c2d9eb0c5d40bd722fc1036ad3b6477e25cdd`.
Each country's name in German, English, Spanish, French and Italian comes
from *Admin 0 – Countries* of the same release,
<https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_countries.zip>,
SHA-256
`5fed433373581fa648920435f937d95f2d3c0200e067409c6478dcdf1b853139`.
[`natural-earth.build.json`](natural-earth.build.json) records both sources,
identity fields, aliases, projections, frames and simplification tolerances.

Natural Earth states that all versions of its raster and vector map data
are in the public domain: the data may be used, modified and distributed
in any manner, for any purpose, without permission and without
attribution. Natural Earth's own words are at
<https://www.naturalearthdata.com/about/terms-of-use/>.

Natural Earth is a public-domain map dataset built through a
collaboration of volunteers and supported by NACIS, the North American
Cartographic Information Society. Crediting it is welcome, not required.

The adaptation in this repository (projection, simplification, SVG paths
and the identifiers attached to each shape) is released by Gramscii under
CC BY 4.0, see `LICENSE`.

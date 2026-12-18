# Field Notes 🌙

A quick look at what Downlight renders, straight from a folder on your disk.

> [!TIP]
> Middle-click any link to open it in a new tab. Each tab keeps its own history.

## Observing plan

- [x] Charge the camera batteries
- [x] Check the Moon phase
- [ ] Find a dark-sky spot :telescope:

| Target | Rises | Best time | Magnitude |
|:--|:-:|:-:|--:|
| Jupiter | 16:42 | 22:00 | −2.7 |
| Orion Nebula | 18:10 | 23:30 | 4.0 |
| Pleiades | 15:05 | 21:00 | 1.6 |

## Light travel time

The time light takes to reach us is $t = \dfrac{d}{c}$, so for the Sun:

$$
t_\odot = \frac{1.496 \times 10^{11}\,\text{m}}{2.998 \times 10^{8}\,\text{m/s}} \approx 499\,\text{s}
$$

## Processing pipeline

```mermaid
flowchart LR
    A[Capture] --> B[Stack frames]
    B --> C{Sharp?}
    C -- yes --> D[Publish]
    C -- no --> A
```

## Script

```python
from datetime import timedelta

def light_time(distance_m: float) -> timedelta:
    """How long light takes to cross a distance."""
    return timedelta(seconds=distance_m / 299_792_458)

print(light_time(1.496e11))  # 0:08:19
```

> [!WARNING]
> Never look at the Sun through a telescope without a proper solar filter.

Notes compiled from the season's sessions.[^1]

[^1]: Times are for Greenwich, in UTC.

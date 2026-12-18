"""Independently select native temperature and coordinate windows with netCDF-C."""
import numpy as np
from netCDF4 import Dataset
from selection import samples
from importlib.metadata import version


def measure(path, family, domain):
    if domain != "geo" or family not in ("netcdf-classic", "netcdf-4"):
        raise ValueError("Unknown climate profile")
    arctic = family == "netcdf-classic"
    regions = []
    with Dataset(path) as root:
        root.set_auto_maskandscale(False)
        field = root["Tair" if arctic else "sst"]
        if field.dimensions != (("time", "y", "x") if arctic else ("time", "lat", "lon")):
            raise ValueError("Unexpected native axis order")
        time = root["time"]
        axis = dict(id="time", unit=time.units, length=time.size)
        if arctic:
            if set(field.coordinates.split()) != {"yc", "xc"}:
                raise ValueError("Missing auxiliary coordinate planes")
            axis.update(coordinateType="lookup", lookup=time[:].tolist())
            origin = (147, 121)
            marker = float(field._FillValue)
        else:
            if not np.all(np.diff(time[:]) == 1):
                raise ValueError("Expected daily time series")
            axis.update(coordinateType="linear", origin=float(time[0]), step=1)
            origin = (1076, 480)
            marker = float(field.missing_value)
            lon, lat = root["lon"][:], root["lat"][:]
            if not all(np.all(np.diff(vector) == .25) for vector in (lon, lat)):
                raise ValueError("Unexpected NOAA grid spacing")
        for index, start in [(0, origin), (time.size // 2, origin), (time.size - 1, origin),
                             (time.size - 1, (field.shape[2]-5, field.shape[1]-3))]:
            region = samples(field[index], ["y", "x"], dataset=field.name, origin=start)
            region["selection"]["fixedIndices"] = [dict(axisId="time", index=index)]
            region["axes"].append(axis)
            region.update(noData=marker, validMask=[v != marker for v in region["values"]])
            if start == origin and len(set(region["validMask"])) != 2:
                raise ValueError("Coast window needs both valid and missing data")
            if not arctic:
                region.update(pixelRegistration="pixel-is-point",
                              pixelToWorld=[.25, 0, float(lon[0]), 0, .25, float(lat[0])])
            regions.append(region)
        if arctic:
            for name in ("xc", "yc"):
                coordinate = root[name]
                if coordinate.dimensions != ("y", "x"):
                    raise ValueError("Mismatched auxiliary coordinate axes")
                for start in (origin, (field.shape[2]-5, field.shape[1]-3)):
                    regions.append(samples(coordinate[:], ["y", "x"], dataset=name, origin=start))
    return dict(regions=regions, evidence=dict(implementation="netCDF4", version=version("netCDF4"),
                                              operation="weather.py", result="success"))

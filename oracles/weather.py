"""Independently select native temperature and coordinate windows with netCDF-C."""
import numpy as np
from netCDF4 import Dataset
from selection import samples
from importlib.metadata import version


def measure(path, family, domain):
    if family == "grib2" and domain == "scientific":
        return forecast(path)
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


def forecast(path):
    """Hash the complete field in big-endian binary64 and sample a missing boundary."""
    import eccodes as ec
    import hashlib
    from datetime import datetime, timezone

    with path.open("rb") as stream:
        g = ec.codes_grib_new_from_file(stream)
        try:
            def get(key):
                return ec.codes_get(g, key)

            def stamp(date, time):
                value = datetime.strptime(f"{get(date)}{get(time):04d}", "%Y%m%d%H%M")
                return value.replace(tzinfo=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

            if (get("scanningMode"), get("gridDefinitionTemplateNumber")) != (64, 10):
                raise ValueError("Expected the native south-to-north Mercator scan")
            a = ec.codes_get_values(g).reshape(get("Nj"), get("Ni"))
            missing = get("missingValue")
            if np.sum(a == missing) != get("numberOfMissing"):
                raise ValueError("Missing-value count differs")
            metadata = dict(orderOfSpatialDifferencing=get("orderOfSpatialDifferencing"),
                            numberOfMissing=get("numberOfMissing"), statisticalProcess=get("typeOfStatisticalProcessing"),
                            duration=get("lengthOfTimeRange"), durationUnit=get("indicatorOfUnitForTimeRange"),
                            unit=get("units"), validTime=stamp("validityDate", "validityTime"),
                            referenceTime=stamp("dataDate", "dataTime"),
                            dataRepresentationTemplateNumber=get("dataRepresentationTemplateNumber"),
                            productDefinitionTemplateNumber=get("productDefinitionTemplateNumber"))
            digest = hashlib.sha256(a.astype(">f8").tobytes()).hexdigest()
            def window(x, y):
                block = samples(a, ["y", "x"], origin=(x, y))
                for axis, key in zip(block["axes"], ("DiInMetres", "DjInMetres"), strict=True):
                    axis.update(coordinateType="linear", unit="m", origin=0, step=get(key))
                block.update(noData=missing, validMask=[v != missing for v in block["values"]])
                return block
            edge = window(a.shape[1]-5, 74)
            if len(set(edge["validMask"])) != 2:
                raise ValueError("Expected missing and valid cells")
            full = dict(axes=edge["axes"], sampleType="float64", sha256=digest,
                        selection=dict(displayAxes=["x", "y"], fixedIndices=[], x=0, y=0,
                                       width=a.shape[1], height=a.shape[0]))
            evidence = dict(implementation="eccodes", version=version("eccodes"), operation="weather.py",
                            result="success", canonicalOutputSha256=digest)
            return dict(evidence=evidence, regions=[full, edge, window(65, 55)], metadata=metadata)
        finally:
            ec.codes_release(g)

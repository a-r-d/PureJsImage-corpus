"""Keep producer metadata separate from the v1 replay contract."""
import unittest

from verify_measurement import check_compatibility


def records():
    build = dict(packageVersion="0.27.0", buildFingerprint="purejsimage-measurements-v1")
    provider = dict(providerId="purejsimage.measurements.reference", providerVersion=1)
    operation = dict(id="purejsimage.measurements.peak-ratio", version=1)
    reader = dict(id="purejsimage/wdf", version="1.0.0")
    roi = dict(x=1, y=0, width=2, height=2)
    project = dict(schemaVersion=1, createdWith=build, providerPolicy=dict(mode="pinned", **provider),
                   hashes=dict(graph="old"), roiSet=dict(schemaVersion=1, rois=[dict(schemaVersion=1)]),
                   sourceReferences=[dict(identity=dict(reader=reader.copy(), datasetId="image"))],
                   graph=dict(schemaVersion=1, nodes=[dict(operation=operation)]))
    job = dict(schemaVersion=1, reader=reader,
               request=dict(schemaVersion=1, operation="peak-ratio", roi=roi, datasetId="image"))
    manifest = dict(schemaVersion=1, job=job,
                    implementation=dict(**build, **provider, implementationVersion="1.0.0"))
    summary = dict(schemaVersion=1, operation="peak-ratio", roi=roi, hashes=project["hashes"].copy())
    return manifest, project, summary


class MeasurementCompatibility(unittest.TestCase):
    def test_version_and_build_are_recorded_in_both_files(self):
        manifest, project, summary = records()
        check_compatibility(manifest, project, summary)
        project["createdWith"].update(packageVersion="0.28.0", buildFingerprint="dev-calculation")
        with self.assertRaisesRegex(ValueError, "producer"):
            check_compatibility(manifest, project, summary)
        manifest["implementation"].update(project["createdWith"])
        check_compatibility(manifest, project, summary)

    def test_unsupported_operations_and_versions_never_replay(self):
        manifest, project, summary = records()
        for obj, key, value in (
                (manifest, "schemaVersion", 2),
                (manifest["job"], "schemaVersion", True),
                (summary, "schemaVersion", 2),
                (project["roiSet"], "schemaVersion", 2),
                (manifest["job"]["reader"], "version", "2.0.0"),
                (manifest["implementation"], "implementationVersion", "2.0.0"),
                (project["graph"]["nodes"][0]["operation"], "version", 2)):
            old = obj[key]
            obj[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "version|implementation"):
                check_compatibility(manifest, project, summary)
            obj[key] = old

    def test_missing_or_incompatible_pin(self):
        for edit in (dict(mode="automatic"), dict(providerId="other.lab"), dict(providerVersion=2),
                     dict(buildFingerprint="exact.other.build")):
            manifest, project, summary = records()
            project["providerPolicy"].update(edit)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "provider"):
                check_compatibility(manifest, project, summary)
        manifest, project, summary = records()
        del project["providerPolicy"]
        with self.assertRaisesRegex(ValueError, "provider"):
            check_compatibility(manifest, project, summary)

    def test_conflicting_summary_and_reader(self):
        manifest, project, summary = records()
        summary["hashes"]["graph"] = "other"
        with self.assertRaisesRegex(ValueError, "summary"):
            check_compatibility(manifest, project, summary)
        manifest, project, summary = records()
        project["sourceReferences"][0]["identity"]["reader"]["id"] = "different"
        with self.assertRaisesRegex(ValueError, "reader"):
            check_compatibility(manifest, project, summary)


if __name__ == "__main__":
    unittest.main()

from whitenoise.storage import CompressedManifestStaticFilesStorage  # type: ignore[import-untyped]


class StaticFilesStorage(CompressedManifestStaticFilesStorage):
    """Hash and compress static files, but only rewrite URLs inside CSS.

    The vendored JS ends with ``sourceMappingURL=...`` comments whose ``.map`` files aren't shipped,
    which the default JS patterns turn into a collectstatic error.
    """

    patterns = tuple(
        (extension, patterns)
        for extension, patterns in CompressedManifestStaticFilesStorage.patterns
        if extension == "*.css"
    )

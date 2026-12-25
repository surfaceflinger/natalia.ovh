{
  lib,
  pkgs,
  runCommand,
  hugo,
  dart-sass,
  lychee,
  cacert,
  lastModifiedDate,
  contentDir ? ../content,
}:

let
  config = builtins.fromTOML (builtins.readFile ../hugo.toml);
  host = lib.removeSuffix "/" (lib.last (lib.splitString "://" config.baseURL));
  age = import ./age.nix {
    inherit lib;
    dateStr = lastModifiedDate;
  };
  generatedStatic = pkgs.callPackage ./fonts.nix { };
  renderImages = pkgs.callPackage ./images.nix { iconSizes = config.params.icon_sizes; };
  scriptTags = pkgs.writeShellScript "script-tags" ''
    # xmllint exits with 11 when the page has no script sources.
    ${pkgs.libxml2.bin}/bin/xmllint --html --nowarning --xpath '//script[@src]' "$1" || test "$?" = 11
  '';
in
runCommand "natalia-ovh"
  {
    nativeBuildInputs = [
      hugo
      dart-sass
      renderImages
      lychee
    ];
    # Lychee initializes its TLS client even for offline checks.
    SSL_CERT_FILE = "${cacert}/etc/ssl/certs/ca-bundle.crt";
    passthru = {
      inherit
        generatedStatic
        age
        renderImages
        ;
    };
  }
  ''
    export HOME=$TMPDIR
    cp ${../hugo.toml} hugo.toml
    cp -r ${../layouts} layouts
    cp -r ${../scss} scss
    cp -rL ${contentDir} content
    mkdir static
    cp -rL --no-preserve=mode ${../static}/. ${generatedStatic}/. static/
    echo ${toString age} > age.txt
    render-images static/assets/img
    hugo build --destination "$out" --printPathWarnings --panicOnWarning
    check() {
      # Lychee resolves //host/path as file://host/path when reading local files.
      lychee --offline --no-progress --root-dir "$out" --index-files index.html \
        --remap ${lib.escapeShellArg "^(https?|file)://${lib.escapeRegex host}/ file://"}"$out/" \
        --exclude '^file://[^/]' "$@"
    }
    # tests/check-site.py decodes XML entities in feed and sitemap URLs.
    check --extensions html,css,md --include-fragments "$out" "$out"/*.txt
    # Lychee groups scripts and code examples together in verbatim mode.
    check --extensions html --include-verbatim --preprocess ${scriptTags} "$out"
  ''

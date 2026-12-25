{
  writeShellApplication,
  coreutils,
  hugo,
  dart-sass,
  watchexec,
  site,
}:

let
  serve = writeShellApplication {
    name = "serve-preview";
    runtimeInputs = [
      coreutils
      hugo
      dart-sass
      site.renderImages
    ];
    text = ''
      root=$PWD
      dev=$(mktemp -d)
      export HOME=$dev TMPDIR=$dev
      trap 'rm -rf "$dev"' EXIT
      cd "$dev"
      cp -rL --no-preserve=mode "$root/content" "$root/static" "$root/layouts" "$root/hugo.toml" .
      ln -s "$root/scss" .
      echo ${toString site.age} > age.txt
      cp -r --no-preserve=mode ${site.generatedStatic}/. static/
      render-images static/assets/img
      hugo server --renderToMemory --disableFastRender --bind 0.0.0.0 --port 1111 "$@"
    '';
  };
in
writeShellApplication {
  name = "preview";
  runtimeInputs = [
    coreutils
    watchexec
  ];
  text = ''
    args=()
    while (($#)); do
      case "$1" in
        -i|--interface|--bind) args+=("--bind=''${2:?missing address}"); shift ;;
        --interface=?*|--bind=?*|-i=?*) args+=("--bind=''${1#*=}") ;;
        -i?*) args+=("--bind=''${1#-i}") ;;
        -p|--port) args+=("--port=''${2:?missing port}"); shift ;;
        --drafts) args+=(--buildDrafts) ;;
        -p?*|--port=?*|-D|-D=?*|--buildDrafts|--buildDrafts=?*) args+=("$1") ;;
        -h|--help)
          echo "usage: preview [-i|--interface|--bind ADDRESS] [-p|--port PORT] [-D|--drafts|--buildDrafts]"
          echo "defaults: 0.0.0.0:1111 (all interfaces), drafts excluded"
          exit 0 ;;
        *) echo "preview: unsupported option $1" >&2; exit 2 ;;
      esac
      shift
    done
    cd "''${PROJECT_ROOT:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
    if [[ ! -f hugo.toml ]]; then
      echo "preview: run from the project root or set PROJECT_ROOT" >&2
      exit 1
    fi
    # Hugo's incremental server keeps withdrawn pages reachable at their old URLs.
    watchexec -n -r --stop-signal INT -w content -w static -w layouts -- \
      ${serve}/bin/serve-preview "''${args[@]}"
  '';
}

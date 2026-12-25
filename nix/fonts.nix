{
  fetchurl,
  runCommand,
  python3,
  cormorant,
  maple-mono,
}:

let
  mirrors = path: [
    "https://cdn.jsdelivr.net/npm/${path}"
    "https://fastly.jsdelivr.net/npm/${path}"
    "https://unpkg.com/${path}"
  ];

  petitFormal = "@fontsource/petit-formal-script@5.3.1";
  petitFormalWoff2 = fetchurl {
    name = "petit-formal-script.woff2";
    urls = mirrors "${petitFormal}/files/petit-formal-script-latin-400-normal.woff2";
    hash = "sha256-FayjXuFqjeATC07HZEiK89Au97kPWjzXQH4twQ4gPRc=";
  };
  petitFormalLicense = fetchurl {
    name = "OFL-PetitFormalScript.txt";
    urls = mirrors "${petitFormal}/LICENSE";
    hash = "sha256-OA7nEUYdwOgvLTjEPPi7+bzNKnA9G5FsY1TWfzWuNJ8=";
  };
  cormorantLicense = fetchurl {
    name = "OFL-CormorantGaramond.txt";
    urls = mirrors "@fontsource/cormorant-garamond@5.3.1/LICENSE";
    hash = "sha256-cy83AJlD5/Q3jPNxE8m8xHFq8AKoWDURqpHtXTdoPnM=";
  };

  pythonWithFonttools = python3.withPackages (ps: [
    ps.fonttools
    ps.brotli
  ]);

  mapleMono = maple-mono.NL-Woff2;
  unicodes = "U+0000-00FF,U+0100-024F,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD,U+2661";
  codeUnicodes = "U+0020-007E,U+00A0-017F,U+2000-206F,U+2190-21FF,U+2500-257F,U+FEFF";
in
runCommand "natalia-fonts" { nativeBuildInputs = [ pythonWithFonttools ]; } ''
  mkdir -p "$out/assets/fonts"
  cd "$out/assets/fonts"
  for flavor in woff2 woff; do
    for face in CormorantGaramond-SemiBold CormorantGaramond-SemiBoldItalic; do
      pyftsubset ${cormorant}/share/fonts/opentype/$face.otf \
        --flavor=$flavor --output-file=$face.$flavor \
        --unicodes="${unicodes}" --name-IDs='*'
    done
    for weight in Regular Italic Bold; do
      pyftsubset ${mapleMono}/share/fonts/woff2/MapleMonoNL-''${weight}.ttf.woff2 \
        --flavor=$flavor --output-file=MapleMonoNL-$weight.$flavor \
        --unicodes="${codeUnicodes}" --name-IDs='*'
    done
  done
  pyftsubset ${petitFormalWoff2} --flavor=woff \
    --output-file=petit-formal-script.woff \
    --unicodes='*' --name-IDs='*'
  python3 -c 'import sys, zipfile; sys.stdout.buffer.write(zipfile.ZipFile("${mapleMono.src}").read("LICENSE.txt"))' > OFL-MapleMono.txt
  cp ${petitFormalWoff2} petit-formal-script.woff2
  cp ${petitFormalLicense} OFL-PetitFormalScript.txt
  cp ${cormorantLicense} OFL-CormorantGaramond.txt
''

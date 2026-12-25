{ pkgs, ... }:

{
  projectRootFile = "flake.nix";

  programs = {
    nixfmt.enable = true;
    ruff-format.enable = true;

    dprint = {
      enable = true;
      # Go templates and case-sensitive XML selectors in the feed stylesheet are hand-formatted.
      includes = [
        "*.js"
        "*.md"
        "*.toml"
      ];
      # The Markdown plugin trims code spans and rejects unbalanced parentheses in link destinations.
      excludes = [
        "layouts/**"
        "**/blog/*.md"
        "**/blog/*/*.md"
      ];
      settings = {
        lineWidth = 120;
        useTabs = true;
        indentWidth = 1;
        plugins = pkgs.dprint-plugins.getPluginList (ps: [
          ps."dprint-plugin-oxc"
          ps."dprint-plugin-markdown"
          ps."dprint-plugin-toml"
        ]);
      };
    };
  };

  settings.formatter.ruff-format.options = [ "--no-cache" ];
}

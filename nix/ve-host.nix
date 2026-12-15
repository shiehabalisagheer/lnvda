# linda_ve_host64.exe alone, the Windows program that runs a Vocalizer Expressive 2 engine in Wine
# for linuxPlatform/vocalizerWine.py, for a package built without the Wine bridge, whose own build
# (nix/wine.nix) includes it. Built in a no-CC derivation, as nix/wine.nix is.
{
  lib,
  stdenvNoCC,
  gnumake,
  mingw64Cc,
  mingw64McfgLib,
}:
stdenvNoCC.mkDerivation {
  pname = "linda-ve-host";
  version = "0.1";

  src = lib.fileset.toSource {
    root = ../.;
    fileset = ../wine/synthhost;
  };

  nativeBuildInputs = [
    gnumake
    mingw64Cc
  ];

  buildPhase = ''
    runHook preBuild
    make -C wine/synthhost BUILD_DIR="$PWD/build" MCFGTHREAD_LIBDIR_64=${mingw64McfgLib} all
    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    install -Dm644 build/bin/linda_ve_host64.exe $out/bin/linda_ve_host64.exe
    runHook postInstall
  '';

  meta = {
    description = "The program that runs a Windows Vocalizer Expressive engine in Wine for Linda";
    license = lib.licenses.gpl2Plus;
    platforms = lib.platforms.linux;
  };
}

# Trusted Upstream Keyrings (`bootstrap/manifests/keyrings/`)

This directory stores **audited upstream public OpenPGP keys (`*.asc`)** used by
`furrbyte_build verify-sources --verify-signatures`.

## Security Rules

1. **Public keys only:** Never store private keys, passphrases, or binary trust databases (`.gpg`, `.kbx`) here.
2. **Audit before committing:** Every `.asc` key file is exported with `--export-options export-minimal --armor` and pinned by its 40-character uppercase fingerprint in `bootstrap/manifests/sources.lock`.
3. **Ephemeral verification:** `furrbyte_build.verify` imports keys into an isolated temporary `GNUPGHOME` for each verification run and never modifies the host user's `~/.gnupg`.
4. **Historical keys (`allow_expired_key = true`):** Keys marked `Historical (expired after signing)` were valid when creating their pinned release signatures (`sig_ts < key_exp_ts`) and reached planned expiration before `2026-12-02` (`ADR-0006`).

## Keyring Files

- `kernel-org.asc` — 6 kernel.org maintainer keys for `gpg-tar-sign` sources
- `gnu-maintainers.asc` — 26 GNU / Savannah / Sourceware maintainer keys
- `upstream-releases.asc` — 16 other upstream release signing keys

## Audited Public Key Inventory (48 Primary Keys)

| Keyring File | Primary Fingerprint (40 hex) | Maintainer UID | Packages | Status |
| --- | --- | --- | --- | --- |
| `kernel-org.asc` | `38A644698C69787344E954CE29EE848AE2CCF3F4` | Andrew G. Morgan <morgan@kernel.org> | libcap | Active (`GOODSIG`) |
| `kernel-org.asc` | `647F28654894E3BD457199BE38DBBDC86092693E` | Greg Kroah-Hartman <gregkh@linuxfoundation.org> | linux | Active (`GOODSIG`) |
| `kernel-org.asc` | `7F2A3D07298149A0793C9A4EA45ABA544CFFD434` | Alexey Gladkov <legion@kernel.org> | kbd | Active (`GOODSIG`) |
| `kernel-org.asc` | `9F6FC345B05BE7E766B83C8F80A77F6095CDE47E` | Stephen Hemminger <stephen@networkplumber.org> | iproute2 | Active (`GOODSIG`) |
| `kernel-org.asc` | `B0C64D14301CC6EFAEDF60E4E4B71D5EEC39C284` | Karel Zak <kzak@redhat.com> | util-linux | Active (`GOODSIG`) |
| `kernel-org.asc` | `EAB33C9690013C733916AC839BA2A5A630CBEA53` | Lucas De Marchi <demarchi@kernel.org> | kmod | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `13975A70E63C361C73AE69EF6EEB81F8981C74C7` | Richard Guenther <richard.guenther@gmail.com> | gcc | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `155D3FC500C834486D1EEA677FD9FCCB000BEEEE` | Jim Meyering <jim@meyering.net> | diffutils, grep, gzip, sed | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `17D3311B14BC0F248267BF020716748A30D155AD` | Karl Berry <karl@freefriends.org> | automake | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `259B3792B3D6D319212CC4DCD5BF9FEB0313653A` | Andreas Gruenbacher <andreas.gruenbacher@gmail.com> | patch | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `325F650C4C2B6AD58807327A3602B07F55D0C732` | Sergey Poznyakoff (Gray) <gray@mirddin.farlep.net> | tar | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `343C2FF0FBEE5EC2EDBEF399F3599FF828C67298` | Niels Möller <nisse@lysator.liu.se> | gmp | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `35B17DF5752577CA0C541CEB94BFDF4484AD142F` | Andreas K. Huettel (at work) <mail@akhuettel.de> | glibc | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `3A24BC1E8FB409FA9F14371813FCEF89DD9E3C4F` | Nick Clifton (Chief Binutils Maintainer) <nickc@redhat.com> | binutils | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `4BE4E62655488EB92ABB468F79FFD94BFCE230B1` | Sergey Poznyakoff <gray@gnu.org.ua> | gdbm | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `6C2B631563B8D330578D3CB474FD3FA2779E7073` | Aaron Merey <amerey@redhat.com> | elfutils | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `6C37DC12121A5006BC1DB804DF6FD971306037D9` | Pádraig Brady <P@draigBrady.com> | coreutils | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `6D4EEB02AD834703510B117680CB727A20C79BB2` | Paul D. Smith <paul@mad-scientist.net> | make | Historical — expired after signing (`EXPKEYSIG`) |
| `gnu-maintainers.asc` | `71C2CC22B1C4602927D2F3AAA7A16B4A2527436A` | Eric Blake <eblake@redhat.com> | m4 | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `7C0135FB088AAF6C66C650B9BB5869F064EA74AB` | Chet Ramey <chet@cwru.edu> | bash, readline | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `7DF84374B1EE1F9764BBE25D0DDCAA3278D5264E` | Akim Demaille <akim.demaille@gmail.com> | bison | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `82F854F3CE73174B8B63174091FCC32B6769AA64` | Zack Weinberg <zackw@panix.com> | autoconf | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `A5189DB69C1164D33002936646502EF796917195` | Bernhard Voelker <mail@bernhard-voelker.de> | findutils | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `A534BE3F83E241D918280AEB5831D11A0D4DB02A` | Vincent Lefevre <vincent@vinc17.net> | mpfr | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `AD17A21EF8AED8F1CC02DBD9F7D5C9BF765C61E3` | Andreas Enge <andreas.enge@inria.fr> | mpc | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `B902B5271325F892AC251AD441633B9FE837F581` | Mike Frysinger <vapier@gentoo.org> | acl, attr | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `BE5C23209ACDDACEB20DB0A28C8189F1988C2166` | Daniel Kiper <dkiper@net-space.pl> | grub | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `D1967C63788713177D861ED7DF597815937EC0D2` | Arnold Robbins <arnold@skeeve.com> | gawk | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `E0FFBD975397F77A32AB76ECB6301D9E1BBEAC08` | Bruno Haible (Free Software Development) <bruno@clisp.org> | gettext, gperf | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `EAF669B31E31E1DECBD11513DDBC579DAB37FBA9` | Gavin Smith (Texinfo maintainer) <GavinSmith0123@gmail.com> | texinfo | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `EC3CFE88F6CA0788774F5C1D1AA44BE649DE760A` | Mark Wielaard <mark@klomp.org> | bzip2 | Active (`GOODSIG`) |
| `gnu-maintainers.asc` | `FA26CA784BE188927F22B99F6570EA01146F7354` | Ileana Dumitrescu <ileanadumi95@protonmail.com> | libtool | Active (`GOODSIG`) |
| `upstream-releases.asc` | `19882D92DDA4C400C22C0D56CC2AF4472167BE03` | Thomas E. Dickey (self-signed w/o SHA1) <dickey@invisible-island.net> | ncurses | Active (`GOODSIG`) |
| `upstream-releases.asc` | `19E2D6D9B46D8DAA6288F877C24E631BABB1FE70` | Jussi Pakkanen <jussi.pakkanen@mailbox.org> | meson | Active (`GOODSIG`) |
| `upstream-releases.asc` | `3176EF7DB2367F1FCA4F306B1F9B0E909AF37285` | Sebastian Pipping <sping@gentoo.org> | expat | Active (`GOODSIG`) |
| `upstream-releases.asc` | `3690C240CE51B4670D30AD1C38EE757D69184620` | Lasse Collin <lasse.collin@tukaani.org> | xz | Active (`GOODSIG`) |
| `upstream-releases.asc` | `3AB057B7E78D945C8C5591FBD36F769BC11804F0` | Theodore Ts'o <tytso@mit.edu> | e2fsprogs | Active (`GOODSIG`) |
| `upstream-releases.asc` | `4EF4AC63455FC9F4545D9B7DEF8FE99528B52FFD` | Zstandard Release Signing Key <signing@zstd.net> | zstd | Active (`GOODSIG`) |
| `upstream-releases.asc` | `56C67868E93390AA1039AD1CE4B29C8D64885307` | Will Estes <westes575@gmail.com> | flex | Active (`GOODSIG`) |
| `upstream-releases.asc` | `5D2FB320B825D93904D205193938F96BDF50FEA5` | Craig Small <csmall@dropbear.xyz> | procps-ng, psmisc | Active (`GOODSIG`) |
| `upstream-releases.asc` | `5ED46A6721D365587791E2AA783FCD8E58BCAFBA` | Mark Adler <madler@alumni.caltech.edu> | zlib | Active (`GOODSIG`) |
| `upstream-releases.asc` | `678CE3FEE430311596DB8C16F52E98007594C21D` | Björn 'besser82' Esser (besser82@fedoraproject.org) <besser82@fedoraproject.org> | libxcrypt | Active (`GOODSIG`) |
| `upstream-releases.asc` | `7E3792A9D8ACF7D633BC1588ED97E90E62AA7E34` | Paul Eggert <eggert@cs.ucla.edu> | tzdata | Active (`GOODSIG`) |
| `upstream-releases.asc` | `A9348594CE31283A826FBDD8D57633D441E25BB5` | Alejandro Colomar <alx@alejandro-colomar.es> | shadow | Active (`GOODSIG`) |
| `upstream-releases.asc` | `BA5473A2B0587B07FB27CF2D216094DFD0CB81EF` | OpenSSL <openssl@openssl.org> | openssl | Historical — expired after signing (`EXPKEYSIG`) |
| `upstream-releases.asc` | `BE04995BA8F90ED0C0C176C471112AB16CB33B3A` | Christos Zoulas (personal key) <christos@zoulas.com> | file | Historical — expired after signing (`EXPKEYSIG`) |
| `upstream-releases.asc` | `DA98F25C0871C49A59EAFF2C4DE8FF2A63C7CC90` | Simon McVittie <smcv@pseudorandom.co.uk> | dbus | Active (`GOODSIG`) |
| `upstream-releases.asc` | `FF360647C7A7147F27DAAEC1B132F881C306590A` | Gavin D. Howard <gavin@gavinhoward.com> | bc | Active (`GOODSIG`) |

# SPDX-License-Identifier: LicenseRef-XGC-NonCommercial-1.0
ARG BASE
FROM ${BASE}
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
COPY ros.txt gazebo.txt /usr/local/share/noetic-inputs/
RUN cd /usr/local/share/noetic-inputs \
 && mapfile -t packages < <(awk '{sub(/#.*/, ""); if(NF) print $1}' ros.txt gazebo.txt | LC_ALL=C sort -u) \
 && test "${#packages[@]}" -gt 0 \
 && apt-get -o APT::Update::Error-Mode=any update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends dpkg-dev "${packages[@]}" \
 && test ! -d /opt/ros \
 && command -v git && command -v dpkg-shlibdeps && command -v flock \
 && python3 -c "import yaml, catkin_pkg, rospkg, Cryptodome" \
 && dpkg-query -W > installed.tsv \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work

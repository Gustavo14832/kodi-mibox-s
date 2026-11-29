cmake_minimum_required(VERSION 3.20)
project(mibox-adaptive NONE)

include(ExternalProject)
find_program(PATCH_PROGRAM patch REQUIRED)
set(ISA_REV 23408503aa0330e5b731977f451bbacf32992e4f)
set(patch "${CMAKE_CURRENT_SOURCE_DIR}/omega.patch")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${patch}")
file(SHA256 "${patch}" patch_hash)
string(SUBSTRING "${patch_hash}" 0 12 patch_id)
set(work "${CMAKE_CURRENT_BINARY_DIR}/${patch_id}")
set(ADAPTIVE_DEPS "${CMAKE_CURRENT_BINARY_DIR}/depends")
configure_file(toolchain.cmake.in adaptive-toolchain.cmake @ONLY)

# Configure the Kodi add-on builder after extracting and patching the actual source.
# It discovers the add-on's own pinned dependencies (including Bento4) from this tree.
ExternalProject_Add(adaptive
  PREFIX "${work}/project"
  BINARY_DIR "${work}/b"
  SOURCE_DIR "${work}/source/inputstream.adaptive"
  URL "https://codeload.github.com/xbmc/inputstream.adaptive/tar.gz/${ISA_REV}"
  URL_HASH SHA256=6dfcb32df918aa083b4af2182bff410a7231dab5baf6bcea1b33fc13b7c20fde
  DOWNLOAD_DIR "${CMAKE_CURRENT_BINARY_DIR}/downloads"
  DOWNLOAD_NAME "inputstream.adaptive-${ISA_REV}.tar.gz"
  PATCH_COMMAND "${PATCH_PROGRAM}" -p1 --batch -i "${patch}"
  CONFIGURE_COMMAND "${CMAKE_COMMAND}" -S "${CORE_SOURCE_DIR}/cmake/addons" -B <BINARY_DIR>
    -G "${CMAKE_GENERATOR}" "-DCMAKE_MAKE_PROGRAM=${CMAKE_MAKE_PROGRAM}"
    "-DCMAKE_TOOLCHAIN_FILE=${CMAKE_CURRENT_BINARY_DIR}/adaptive-toolchain.cmake"
    "-DADDONS_DEFINITION_DIR=${CMAKE_CURRENT_SOURCE_DIR}/definition"
    "-DADDON_SRC_PREFIX=${work}/source" "-DCORE_SOURCE_DIR=${CORE_SOURCE_DIR}"
    "-DBUILD_DIR=${work}/d"
    "-DADDON_DEPENDS_PATH=${ADAPTIVE_DEPS}" "-DTARBALL_DIR=${CMAKE_CURRENT_BINARY_DIR}/downloads"
    "-DCMAKE_INSTALL_PREFIX=${CMAKE_CURRENT_BINARY_DIR}/stage"
    "-DPATCH_EXECUTABLE=${PATCH_PROGRAM}" -DCORE_SYSTEM_NAME=android
    -DADDONS_TO_BUILD=inputstream.adaptive -DOVERRIDE_PATHS=ON
  BUILD_COMMAND "${CMAKE_COMMAND}" --build <BINARY_DIR> --target inputstream.adaptive
  INSTALL_COMMAND "")
ExternalProject_Add_StepDependencies(adaptive configure
  "${CMAKE_CURRENT_BINARY_DIR}/adaptive-toolchain.cmake")

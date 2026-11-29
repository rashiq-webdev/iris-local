cmake_minimum_required(VERSION 3.22.1)
project("jarvis_llm" LANGUAGES C CXX)

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED true)

# llama.cpp v1.0.0, downloaded outside the project (it is not part of this repository):
# git clone --depth 1 --branch v1.0.0 https://github.com/ggml-org/llama.cpp %USERPROFILE%\sdk\llama.cpp-v1.0.0
if(NOT DEFINED LLAMA_SRC)
    message(FATAL_ERROR "LLAMA_SRC (the llama.cpp source folder) is not set")
endif()

# 64-bit ARM phones (llama.cpp's own Android example settings, minus KleidiAI, which downloads code at build time).
set(GGML_SYSTEM_ARCH "ARM")
set(GGML_CPU_KLEIDIAI OFF CACHE BOOL "" FORCE)
# The user's phone (Snapdragon 7+ Gen 3, Armv9) has dot-product and int8 matrix instructions: llama.cpp's fast ARM
# kernels (and Q4_0 repacking) need them. Not for phones without i8mm.
set(GGML_NATIVE OFF CACHE BOOL "" FORCE)
set(GGML_CPU_ARM_ARCH "armv8.6-a+dotprod+i8mm" CACHE STRING "" FORCE)
set(GGML_OPENMP ON CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_SERVER OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_APP OFF CACHE BOOL "" FORCE)
set(LLAMA_OPENSSL OFF CACHE BOOL "" FORCE)
add_subdirectory(${LLAMA_SRC} build-llama)

add_library(jarvis_llm SHARED jarvis_llm.cpp)
target_include_directories(jarvis_llm PRIVATE ${LLAMA_SRC}/include ${LLAMA_SRC}/ggml/include)
target_link_libraries(jarvis_llm llama android log)

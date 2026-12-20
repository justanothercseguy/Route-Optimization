cmake_minimum_required(VERSION 3.16)
project(vrp_solver CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()
if(MSVC)
  add_compile_options(/W4 /utf-8 /bigobj)
else()
  add_compile_options(-Wall -Wextra)
endif()

option(VRP_BUILD_TESTS "Build unit tests (downloads GoogleTest)" ON)

add_library(vrp_core
  src/instance.cpp
  src/solution.cpp
  src/validator.cpp
  src/kdtree.cpp
  src/solver.cpp
  src/fleet_limit.cpp
  src/exact/exact.cpp
  src/construction/construction.cpp
  src/local_search/search_state.cpp
  src/local_search/local_search.cpp
  src/metaheuristics/simulated_annealing.cpp
  src/metaheuristics/ruin_recreate.cpp
  src/graph/road_graph.cpp
)
target_include_directories(vrp_core PUBLIC include third_party)

add_executable(vrp_solver app/main.cpp)
target_link_libraries(vrp_solver PRIVATE vrp_core)

if(VRP_BUILD_TESTS)
  # Use an installed GoogleTest if there is one (apt install libgtest-dev),
  # otherwise download it.
  find_package(GTest QUIET)
  if(NOT GTest_FOUND)
    include(FetchContent)
    FetchContent_Declare(googletest
      URL https://github.com/google/googletest/archive/refs/tags/v1.15.2.tar.gz
      DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
    set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
    FetchContent_MakeAvailable(googletest)
  endif()
  enable_testing()
  add_executable(vrp_tests
    tests/test_helpers.cpp
    tests/test_validator.cpp
    tests/test_exact.cpp
    tests/test_segment.cpp
    tests/test_construction.cpp
    tests/test_fleet_limit.cpp
    tests/test_local_search.cpp
    tests/test_graph.cpp
    tests/test_traffic.cpp
  )
  target_link_libraries(vrp_tests PRIVATE vrp_core GTest::gtest_main)
  include(GoogleTest)
  gtest_discover_tests(vrp_tests)
endif()

# Appended into a scratch copy of ares (never committed) by tools/ares_vi/build_vis_ares.sh
add_executable(vis_ares ${VIS_ARES_SRC})
target_link_libraries(vis_ares PRIVATE ares::ares ares::mia ares::nall libco)
target_include_directories(vis_ares PRIVATE ${CMAKE_SOURCE_DIR} ${CMAKE_SOURCE_DIR}/ares)
target_compile_definitions(vis_ares PRIVATE MIA_LIBRARY)
if(ARES_ENABLE_CHD)
  target_link_libraries(vis_ares PRIVATE chdr-static)
endif()

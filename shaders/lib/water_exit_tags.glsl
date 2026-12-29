#ifndef AURORA_WATER_EXIT_TAGS_INCLUDED
#define AURORA_WATER_EXIT_TAGS_INCLUDED
// Alpha bytes 2 and 3 belong to waterfall impacts. Byte 4 is evidence
// of a shallow viewing angle only. Never use it as an optical interface.
// The independent additive red counter must still equal exactly one.
const float WATER_GRAZING_EXIT = 4.0 / 255.0;
#endif

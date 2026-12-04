// Cloud fixture only: stock Minecraft feeds four shared vertices per face and
// draws two indexed triangles. gl_VertexID must correspond to a corner, even
// when the same vertex appears in both triangles.
void drawIndexedCloudQuad(const TerrainMesh& mesh) {
    using Vertex = std::array<GLfloat,16>;
    if (mesh.vertices.size()%6 != 0) throw Failure("cloud quad","Incomplete face");
    std::vector<Vertex> corners;
    std::vector<GLuint> indices;
    for (std::size_t i=0; i<mesh.vertices.size(); i+=6) {
        if (mesh.vertices[i]!=mesh.vertices[i+3] || mesh.vertices[i+2]!=mesh.vertices[i+4])
            throw Failure("cloud quad","Faces must be two triangles sharing corners 0 and 2");
        const GLuint base = static_cast<GLuint>(corners.size());
        for (const std::size_t k : {0,1,2,5}) corners.push_back(mesh.vertices[i+k]);
        for (const GLuint k : {0u,1u,2u,0u,2u,3u}) indices.push_back(base+k);
    }
    glMatrixMode(GL_PROJECTION); glLoadMatrixf(mesh.projection.data());
    glMatrixMode(GL_MODELVIEW); glLoadMatrixf(mesh.modelView.data());
    glColor4f(1,1,1,1);
    const auto bind = Context::loadFunction<PFNGLBINDBUFFERPROC>("glBindBuffer");
    const auto unit = Context::loadFunction<PFNGLCLIENTACTIVETEXTUREPROC>("glClientActiveTexture");
    bind(GL_ARRAY_BUFFER,0);
    bind(GL_ELEMENT_ARRAY_BUFFER,0);
    const GLsizei stride = sizeof(Vertex);
    auto at = [&](std::size_t offset){return static_cast<const void*>(corners.front().data()+offset);};
    glEnableClientState(GL_VERTEX_ARRAY); glVertexPointer(3,GL_FLOAT,stride,at(0));
    glEnableClientState(GL_NORMAL_ARRAY); glNormalPointer(GL_FLOAT,stride,at(3));
    for (unsigned k=0;k<2;++k) {
        unit(GL_TEXTURE0+k); glEnableClientState(GL_TEXTURE_COORD_ARRAY);
        glTexCoordPointer(2,GL_FLOAT,stride,at(6+2*k));
    }
    unit(GL_TEXTURE0);
    glDrawElements(GL_TRIANGLES,static_cast<GLsizei>(indices.size()),GL_UNSIGNED_INT,indices.data());
    for (unsigned k=0;k<2;++k) {
        unit(GL_TEXTURE0+k); glDisableClientState(GL_TEXTURE_COORD_ARRAY);
    }
    unit(GL_TEXTURE0); glDisableClientState(GL_NORMAL_ARRAY); glDisableClientState(GL_VERTEX_ARRAY);
    checkGl("indexed native cloud quad");
}

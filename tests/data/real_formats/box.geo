// Written for the 4Dpapers test suite: a 2 x 1 x 1 box of tetrahedra.
SetFactory("OpenCASCADE");
Box(1) = {0, 0, 0, 2, 1, 1};
Mesh.MeshSizeMax = 0.5;
Mesh.MeshSizeMin = 0.5;

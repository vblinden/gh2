import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.address.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

public class DecompileStrings extends GhidraScript {
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String outDir = args[0];
        String needle = args.length > 1 ? args[1] : "";
        new File(outDir).mkdirs();
        String safe = needle.replaceAll("[^A-Za-z0-9_]+", "_");
        PrintWriter w = new PrintWriter(new FileWriter(new File(outDir, "str_" + safe + ".c")));
        DecompInterface ifc = new DecompInterface();
        ifc.openProgram(currentProgram);
        Set<Long> seen = new HashSet<>();
        FunctionManager fm = currentProgram.getFunctionManager();
        DataIterator di = currentProgram.getListing().getDefinedData(true);
        int found = 0, funcs = 0;
        while (di.hasNext()) {
            Data d = di.next();
            if (!(d.getValue() instanceof String)) continue;
            String s = (String) d.getValue();
            if (!s.contains(needle)) continue;
            found++;
            w.println("// STRING " + d.getAddress() + ": " + s.replace("\n", "\\n"));
            Reference[] refs = getReferencesTo(d.getAddress());
            for (Reference r : refs) {
                Address from = r.getFromAddress();
                Function f = fm.getFunctionContaining(from);
                if (f == null) { w.println("//   xref " + from + " (no function)"); continue; }
                w.println("//   xref " + from + " in " + f.getName() + " @ " + f.getEntryPoint());
                if (seen.contains(f.getEntryPoint().getOffset())) continue;
                seen.add(f.getEntryPoint().getOffset());
                DecompileResults res = ifc.decompileFunction(f, 30, monitor);
                if (res != null && res.decompileCompleted()) {
                    w.println(res.getDecompiledFunction().getC());
                    funcs++;
                }
            }
        }
        w.close();
        println("DecompileStrings: needle='" + needle + "' strings=" + found + " funcs=" + funcs);
    }
}
